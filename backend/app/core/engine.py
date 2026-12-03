"""NeuroRoute execution engine.

Input → Complexity Estimator → Graph planning (per level) → Async execution → Confidence check
→ Escalate / terminate. Every step is streamed as an event so the UI can draw the graph live.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from app import db
from app.core import confidence as cf
from app.core.estimator import Analysis, Estimator
from app.core.optimizer import Optimizer
from app.core.prompts import (ANSWER_SYSTEM, ESCALATION_ADDENDUM, HIGH_RISK_ADDENDUM, JUDGE_PROMPT,
                              VERIFY_PROMPT, VISION_PROMPT)
from app.providers.hub import ModelHub, ProviderError, decode_data_url
from app.rag.index import KBIndex, format_context
from app.security import MAX_AUDIO_CHARS, MAX_HISTORY, MAX_IMAGE_CHARS, MAX_QUERY_CHARS
from app.tools import calculator, web

log = logging.getLogger("neuroroute.engine")

MODES = {
    "eco": {"max_cost": 0.002, "max_latency_ms": 9000, "max_level": 1, "thr_shift": -0.06, "voters": 2},
    "balanced": {"max_cost": 0.01, "max_latency_ms": 18000, "max_level": 2, "thr_shift": 0.0, "voters": 2},
    "max": {"max_cost": 0.05, "max_latency_ms": 45000, "max_level": 2, "thr_shift": 0.05, "voters": 3},
}
THRESHOLDS = {"low": 0.70, "medium": 0.76, "high": 0.82}
LEVEL_NAMES = {0: "L0 · Small model", 1: "L1 · Medium model + evidence", 2: "L2 · Ensemble + verifier"}


@dataclass
class Policy:
    name: str
    start_level: int | None
    max_level: int | None
    judge: bool
    retrieval: str  # adaptive | none | all
    tools: bool
    fast_paths: bool
    label: str


STRATEGIES = {
    "adaptive": Policy("adaptive", None, None, True, "adaptive", True, True, "NeuroRoute (adaptive)"),
    "fixed_small": Policy("fixed_small", 0, 0, False, "none", False, False, "Fixed: small model"),
    "fixed_large": Policy("fixed_large", 1, 1, False, "none", False, False, "Fixed: large model"),
    "fixed_full": Policy("fixed_full", 2, 2, False, "all", True, False, "Fixed: full pipeline"),
}


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=MAX_QUERY_CHARS)


# Conversation memory is deliberately small: only the last few turns, each truncated, so follow-ups
# can be resolved ("and when do they expire?") without inflating every call's token cost.
HISTORY_TURNS = 4            # messages kept (2 user/assistant exchanges)
HISTORY_CHARS = {"user": 200, "assistant": 350}


def format_history(turns: list[ChatTurn]) -> str:
    lines = []
    for t in turns[-HISTORY_TURNS:]:
        text = " ".join(t.content.split())
        cap = HISTORY_CHARS[t.role]
        lines.append(f"{t.role.upper()}: {text[:cap] + ('…' if len(text) > cap else '')}")
    return "\n".join(lines)


class RunRequest(BaseModel):
    # size caps protect the free API quotas on the public deployment (see app/security.py)
    query: str = Field("", max_length=MAX_QUERY_CHARS)
    history: list[ChatTurn] = Field([], max_length=MAX_HISTORY)  # earlier turns (client sends the last few)
    image: str | None = Field(None, max_length=MAX_IMAGE_CHARS)  # data URL
    audio: str | None = Field(None, max_length=MAX_AUDIO_CHARS)  # data URL
    mode: Literal["eco", "balanced", "max"] = "balanced"
    strategy: Literal["adaptive", "fixed_small", "fixed_large", "fixed_full"] = "adaptive"
    force_level: int | None = Field(None, ge=0, le=2)
    learn: bool = True
    source: str = Field("ui", max_length=32)


@dataclass
class NodeOut:
    value: Any
    cost: float = 0.0
    tokens: int = 0
    model: str | None = None
    preview: str = ""
    detail: dict = field(default_factory=dict)


@dataclass
class GenResult:
    text: str
    model: str
    tool_used: bool = False
    tool_results: list[str] = field(default_factory=list)


class Run:
    def __init__(self, req: RunRequest, queue: asyncio.Queue):
        self.id = uuid.uuid4().hex[:12]
        self.req = req
        self.q = queue
        self.t0 = time.perf_counter()
        self.cost = 0.0
        self.tokens = 0
        self.models: list[str] = []
        self.nodes: list[dict] = []
        self.level_cost: dict[int, float] = {}
        self.cache: dict[str, Any] = {}
        self.display_query = ""
        self.history = ""  # compact transcript of earlier chat turns (see format_history)

    def ms(self) -> float:
        return round((time.perf_counter() - self.t0) * 1000, 1)

    async def emit(self, type_: str, **data) -> None:
        await self.q.put({"type": type_, "t": self.ms(), **data})

    async def node(self, nid: str, label: str, kind: str, deps: list[str], fn, *, model: str | None = None,
                   level: int | None = None, edge: str | None = None):
        rec = {"id": nid, "label": label, "kind": kind, "deps": deps, "model": model, "level": level,
               "edge": edge, "start": self.ms(), "status": "running"}
        self.nodes.append(rec)
        await self.emit("node_start", node=dict(rec))
        try:
            out: NodeOut = await fn()
        except asyncio.CancelledError:  # e.g. an ensemble straggler that was cut off
            rec.update(status="skipped", end=self.ms(), error="cut off: slower than the rest of the ensemble")
            self.q.put_nowait({"type": "node_end", "t": self.ms(), "node": dict(rec)})
            raise
        except Exception as e:
            rec.update(status="error", end=self.ms(), error=str(e)[:300])
            await self.emit("node_end", node=dict(rec))
            raise
        rec.update(status="done", end=self.ms(), cost=out.cost, tokens=out.tokens,
                   model=out.model or model, preview=out.preview[:240], detail=out.detail)
        self.cost += out.cost
        self.tokens += out.tokens
        if level is not None:
            self.level_cost[level] = self.level_cost.get(level, 0.0) + out.cost
        if out.model and out.model not in self.models:
            self.models.append(out.model)
        await self.emit("node_end", node=dict(rec))
        return out.value


class Engine:
    # L2 ensemble: once the first member answers, wait at most this long (or GRACE_FACTOR x its
    # latency, whichever is larger) for the others; slower members are cut off.
    STRAGGLER_GRACE_S = 10.0
    GRACE_FACTOR = 2.0

    def __init__(self, hub: ModelHub, kb: KBIndex, estimator: Estimator, optimizer: Optimizer):
        self.hub, self.kb, self.estimator, self.optimizer = hub, kb, estimator, optimizer

    async def _ensemble(self, coros: list) -> list:
        """Run ensemble members in parallel without letting one slow free-tier model stall the run.
        Returns one entry per member: its result, or the exception (CancelledError if cut off)."""
        tasks = [asyncio.ensure_future(c) for c in coros]
        t0 = time.perf_counter()
        pending = set(tasks)
        while pending:  # wait for the first *successful* member
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            if any(not t.cancelled() and t.exception() is None for t in done):
                break
        if pending:
            grace = max(self.STRAGGLER_GRACE_S, self.GRACE_FACTOR * (time.perf_counter() - t0))
            _, pending = await asyncio.wait(pending, timeout=grace)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        out = []
        for t in tasks:
            out.append(asyncio.CancelledError("cut off") if t.cancelled() else (t.exception() or t.result()))
        return out

    # ================================================================= public API
    async def stream(self, req: RunRequest):
        q: asyncio.Queue = asyncio.Queue()
        run = Run(req, q)

        async def runner():
            try:
                await self.execute(run)
            except Exception as e:  # never leave the client hanging
                log.exception("run failed")
                await run.emit("error", message=str(e)[:500])
            finally:
                await q.put(None)

        task = asyncio.create_task(runner())
        try:
            while True:
                ev = await q.get()
                if ev is None:
                    break
                yield ev
        finally:
            if not task.done():
                task.cancel()

    async def run_sync(self, req: RunRequest) -> dict:
        final, error = None, None
        async for ev in self.stream(req):
            if ev["type"] == "final":
                final = ev["trace"]
            elif ev["type"] == "error":
                error = ev["message"]
        if final is None:
            raise ProviderError(error or "run produced no result")
        return final

    # ================================================================= orchestration
    async def execute(self, run: Run) -> None:
        req = run.req
        policy = STRATEGIES[req.strategy]
        mode = MODES[req.mode]
        query = req.query.strip()
        has_image = bool(req.image)
        await run.emit("start", id=run.id, query=query, strategy=req.strategy, strategy_label=policy.label,
                       mode=req.mode)

        await run.node("input", "Input", "input", [], _const(NodeOut(
            None, preview=(query[:120] or "(no text)") + (" · image" if has_image else "")
            + (" · audio" if req.audio else ""))))
        prev = "input"

        if req.audio:
            audio, mime = decode_data_url(req.audio)

            async def asr():
                r = await self.hub.transcribe(audio, mime)
                return NodeOut(r.text, cost=r.cost, model=r.model_label, preview=r.text)

            text = await run.node("transcribe", "Speech → text", "asr", [prev], asr)
            await run.emit("transcript", text=text)
            query = (query + "\n" + text).strip()
            prev = "transcribe"
        if not query and has_image:
            query = "Describe this image in detail."
        if not query:
            raise ValueError("Empty request")
        raw_query = query
        run.display_query = raw_query  # includes the transcript for voice input
        run.history = format_history(req.history)
        prev_user = next((t.content for t in reversed(req.history) if t.role == "user"), "")
        if prev_user and len(query.split()) < 12:
            # short follow-up: give the estimator, retrieval and the judge the previous question too
            query = f"{query}\n(Follow-up to: {' '.join(prev_user.split())[:200]})"

        async def estimate():
            a = await self.estimator.analyze(query, has_image, bool(req.audio), self.hub)
            return NodeOut(a, cost=a.cost, preview=f"{a.category_label} · complexity {a.complexity:.2f} · "
                           f"{a.risk} risk", detail={"method": a.method})

        an: Analysis = await run.node("estimator", "Complexity estimator", "estimator", [prev], estimate)
        await run.emit("analysis", analysis=an.model_dump())

        # ---- zero-LLM fast path: pure arithmetic goes straight to the calculator
        if policy.fast_paths and not has_image:
            direct = calculator.try_direct(raw_query)
            if direct:
                expr, val = direct
                await run.emit("route", start_level=-1, max_level=-1, threshold=0.0, budget=mode, bandit=[],
                               plan="Exact tool path (no LLM needed)")
                await run.node("calc_direct", "Calculator (exact)", "tool", ["estimator"],
                               _const(NodeOut(val, preview=f"{expr} = {val}")))
                answer = f"**{expr} = {val}**\n\n_Computed exactly by the calculator tool — no language model was needed._"
                results = [{"level": -1, "answer": answer, "confidence": 0.99, "signals": {"tool": 1.0},
                            "issues": "", "check_id": "calc_direct", "passages": []}]
                await self._finish(run, an, policy, mode, results, "exact_tool", -1, 0.0)
                return

        # ---- routing decision
        threshold = round(THRESHOLDS[an.risk] + mode["thr_shift"], 3)
        max_level = policy.max_level if policy.max_level is not None else mode["max_level"]
        bandit: list[dict] = []
        if policy.start_level is not None:
            start = policy.start_level
        elif req.force_level is not None:
            start = max(0, min(req.force_level, max_level))
        else:
            floor = min(2, max_level) if an.risk == "high" else 0
            start, bandit = self.optimizer.choose_start(an.category, an.suggested_level, floor, max_level)
        await run.emit("route", start_level=start, max_level=max_level, threshold=threshold, budget=mode,
                       bandit=bandit, plan=LEVEL_NAMES[start])

        # ---- level loop with confidence-driven escalation
        level, issues, entry = start, "", "estimator"
        results: list[dict] = []
        stop_reason = "fixed_pipeline"
        level_latency: dict[int, float] = {}
        while True:
            t_level = run.ms()
            res = await self.run_level(run, level, query, an, policy, mode, issues, entry,
                                       edge="escalate" if results else None)
            level_latency[level] = run.ms() - t_level
            results.append(res)
            passed = res["confidence"] is not None and res["confidence"] >= threshold
            await run.emit("confidence", level=level, score=res["confidence"], signals=res["signals"],
                           threshold=threshold, passed=passed, issues=res["issues"])
            if policy.name != "adaptive":
                stop_reason = "fixed_pipeline"
                break
            if passed:
                stop_reason = "confident"
                break
            if level >= max_level:
                stop_reason = "max_level"
                break
            est_cost, est_lat = self.optimizer.estimate(level + 1)
            if run.cost + est_cost > mode["max_cost"]:
                stop_reason = "budget_cost"
                break
            if run.ms() + est_lat > mode["max_latency_ms"]:
                stop_reason = "budget_latency"
                break
            await run.emit("escalate", from_level=level, to_level=level + 1,
                           reason=f"confidence {res['confidence']:.2f} < threshold {threshold:.2f}"
                           + (f" — {res['issues']}" if res["issues"] else ""))
            issues, entry, level = res["issues"], res["check_id"], level + 1

        # ---- learning
        if policy.name == "adaptive" and req.learn:
            for r in results:
                self.optimizer.update(an.category, r["level"], (r["confidence"] or 0) >= threshold,
                                      run.level_cost.get(r["level"], 0.0), level_latency.get(r["level"], 0.0))
        await self._finish(run, an, policy, mode, results, stop_reason, start, threshold)

    async def _finish(self, run, an, policy, mode, results, stop_reason, start, threshold):
        scored = [r for r in results if r["confidence"] is not None]
        best = max(scored, key=lambda r: (r["confidence"], r["level"])) if scored else results[-1]
        await run.node("output", "Output", "output", [results[-1]["check_id"]],
                       _const(NodeOut(None, preview=best["answer"][:200])))
        trace = {
            "id": run.id, "query": run.display_query or run.req.query or "(media)", "answer": best["answer"],
            "strategy": policy.name, "strategy_label": policy.label, "mode": run.req.mode,
            "category": an.category, "category_label": an.category_label, "risk": an.risk,
            "complexity": an.complexity, "start_level": start, "final_level": best["level"],
            "levels_run": len(results), "confidence": best["confidence"], "threshold": threshold,
            "cost": round(run.cost, 7), "latency_ms": run.ms(), "tokens": run.tokens,
            "stop_reason": stop_reason, "models": run.models, "nodes": run.nodes,
            "levels": [{k: v for k, v in r.items() if k != "passages"} for r in results],
            "citations": best.get("passages", []), "analysis": an.model_dump(), "source": run.req.source,
        }
        try:
            db.save_trace(trace)
        except Exception as e:
            log.warning("could not save trace: %s", e)
        await run.emit("final", trace=trace)

    # ================================================================= one level of the graph
    async def run_level(self, run: Run, level: int, query: str, an: Analysis, policy: Policy, mode: dict,
                        issues: str, entry: str, edge: str | None) -> dict:
        await run.emit("level_start", level=level, name=LEVEL_NAMES[level])
        passages, deps = await self.ensure_context(run, level, query, an, policy, entry, edge)
        context = format_context(passages)
        tools = self.tool_schemas(an, policy)
        gen_deps = deps or [entry]
        gen_edge = None if deps else edge

        if level < 2:
            role = "small" if level == 0 else "medium"
            gid = f"gen_L{level}"
            g = await self.generate(run, gid, role, query, context, tools, an, issues, gen_deps, level, gen_edge)
            answer = g.text
            signals = {"hedge": cf.hedge_score(answer)}
            if passages:
                signals["grounding"] = round(cf.grounding_score(answer, context), 3)
            if g.tool_used:
                signals["tool"] = 1.0
            check_id, judge_issues = gid, ""
            if policy.judge:
                fast = (level == 0 and an.risk == "low" and an.complexity < 0.22 and signals["hedge"] == 1.0
                        and an.category in ("simple", "factual", "creative") and an.confidence >= 0.6)
                if fast:
                    conf = round(0.78 + 0.2 * an.confidence, 3)
                    await run.node(f"check_L{level}", "Fast-accept check", "check", [gid], _const(NodeOut(
                        conf, preview=f"trivial low-risk request → accepted without judge ({conf:.2f})")),
                        level=level)
                    signals["fast_accept"] = conf
                    return {"level": level, "answer": answer, "confidence": conf, "signals": signals,
                            "issues": "", "check_id": f"check_L{level}", "passages": passages,
                            "model": g.model}
                score, judge_issues = await self.judge(run, level, query, context, answer, gid)
                signals["judge"] = score
                check_id = f"judge_L{level}"
            conf = cf.combine(signals) if policy.judge else None
            return {"level": level, "answer": answer, "confidence": conf, "signals": signals,
                    "issues": judge_issues, "check_id": check_id, "passages": passages, "model": g.model}

        # ---- level 2: parallel ensemble + verifier/synthesiser
        roles = ["medium", "large"] + (["alt"] if mode["voters"] >= 3 else [])
        excludes: list[set[str]] = []
        used: set[str] = set()
        for r in roles:
            excludes.append(set(used))
            spec = self.hub.primary(r, used)
            if spec:
                used.add(spec.key)
        gens = await self._ensemble([
            self.generate(run, f"gen_L2_{r}", r, query, context, tools, an, issues, gen_deps, 2, gen_edge, ex)
            for r, ex in zip(roles, excludes)])
        ok = [(r, g) for r, g in zip(roles, gens) if not isinstance(g, BaseException)]
        if not ok:
            raise ProviderError(f"all ensemble members failed: {gens[0]}")
        gen_ids = [f"gen_L2_{r}" for r, _ in ok]
        cand = "\n\n".join(f"CANDIDATE {chr(65+i)} ({g.model}):\n{g.text}" for i, (_, g) in enumerate(ok))
        risk_note = HIGH_RISK_ADDENDUM if an.risk == "high" else ""

        async def verify():
            prompt = VERIFY_PROMPT.format(question=query, risk_note=risk_note, candidates=cand,
                                          context=f"\nCONTEXT:\n{context[:4000]}\n" if context else "")
            r = await self.hub.chat("verifier", [{"role": "user", "content": prompt}], temperature=0.1,
                                    max_tokens=1100)
            return NodeOut(r.text, cost=r.cost, tokens=r.input_tokens + r.output_tokens, model=r.model_label,
                           preview=r.text[:240])

        vtext = await run.node("verify_L2", "Verifier + synthesis", "verify", gen_ids, verify, level=2,
                               model=_label(self.hub.primary("verifier")))
        final = cf.parse_final(vtext) or ok[0][1].text
        vconf = cf.parse_score(vtext, "CONFIDENCE")
        agree = cf.parse_score(vtext, "AGREEMENT")
        signals = {"hedge": cf.hedge_score(final)}
        if vconf is not None:
            signals["verifier"] = vconf
        if agree is not None:
            signals["agreement"] = agree
        if passages:
            signals["grounding"] = round(cf.grounding_score(final, context), 3)
        if any(g.tool_used for _, g in ok):
            signals["tool"] = 1.0
        return {"level": 2, "answer": final, "confidence": cf.combine(signals), "signals": signals,
                "issues": "", "check_id": "verify_L2", "passages": passages,
                "model": " + ".join(g.model for _, g in ok)}

    # ================================================================= building blocks
    async def ensure_context(self, run, level, query, an, policy, entry, edge):
        passages: list[dict] = []
        deps: list[str] = []
        image = run.req.image
        if image:
            if "vision" not in run.cache:
                async def vision():
                    msg = [{"role": "user", "content": [
                        {"type": "text", "text": VISION_PROMPT.format(question=query)},
                        {"type": "image_url", "image_url": {"url": image}}]}]
                    r = await self.hub.chat("vision", msg, needs_vision=True, temperature=0.1, max_tokens=700)
                    return NodeOut(r.text, cost=r.cost, tokens=r.input_tokens + r.output_tokens,
                                   model=r.model_label, preview=r.text)

                run.cache["vision"] = await run.node("vision", "Vision analysis", "vision", [entry], vision,
                                                     level=level, model=_label(self.hub.primary("vision")), edge=edge)
                run.cache["vision_level"] = level
            passages.append({"source": "Image analysis (vision model)", "text": run.cache["vision"][:2500]})
            if run.cache.get("vision_level") == level:
                deps.append("vision")

        if policy.retrieval == "none":
            return passages, deps
        want_kb = policy.retrieval == "all" or an.needs["kb"] or (level >= 1 and an.kb_score >= 0.3)
        want_web = policy.retrieval == "all" or an.needs["web"] or (
            level >= 1 and not an.needs["kb"] and an.category in ("factual", "reasoning", "high_risk", "current"))

        if want_kb:
            if "kb" not in run.cache:
                async def rag():
                    hits, cost = await self.kb.search(query, self.hub, k=3)
                    return NodeOut(hits, cost=cost, model="BM25 + Gemini embeddings" if self.kb.emb is not None
                                   else "BM25", preview=" | ".join(h["source"] for h in hits),
                                   detail={"hits": [{"source": h["source"], "score": h["score"]} for h in hits]})

                run.cache["kb"] = await run.node("retrieve_kb", "Knowledge-base RAG", "retrieval", [entry], rag,
                                                 level=level, edge=edge)
                run.cache["kb_level"] = level
            passages.extend(run.cache["kb"])
            if run.cache.get("kb_level") == level:
                deps.append("retrieve_kb")
        if want_web:
            if "web" not in run.cache:
                async def search():
                    hits = await web.gather_evidence(query[:300])
                    return NodeOut(hits, model="DuckDuckGo + Wikipedia",
                                   preview=" | ".join(h["source"][:60] for h in hits) or "no results")

                run.cache["web"] = await run.node("web_search", "Web evidence", "retrieval", [entry], search,
                                                  level=level, edge=edge)
                run.cache["web_level"] = level
            passages.extend(run.cache["web"])
            if run.cache.get("web_level") == level:
                deps.append("web_search")
        return passages, deps

    def tool_schemas(self, an: Analysis, policy: Policy) -> list[dict] | None:
        if not policy.tools:
            return None
        tools = []
        if an.needs["calculator"] or an.category in ("math", "reasoning") or policy.name == "fixed_full":
            tools.append(calculator.SCHEMA)
        if an.needs["datetime"]:
            tools.append(web.DATETIME_SCHEMA)
        return tools or None

    async def generate(self, run, gid, role, query, context, tools, an, issues, deps, level, edge=None,
                       exclude=None) -> GenResult:
        system = ANSWER_SYSTEM + (HIGH_RISK_ADDENDUM if an.risk == "high" else "")
        if issues:
            system += ESCALATION_ADDENDUM.format(issues=issues)
        history = (f"CONVERSATION SO FAR (only to resolve references):\n{run.history}\n\n"
                   if run.history else "")
        user = history + (f"CONTEXT:\n{context}\n\n" if context else "") + f"QUESTION: {query}"
        role_label = {"small": "Small LLM", "medium": "Medium LLM", "large": "Large LLM", "alt": "Alt LLM"}[role]

        async def fn():
            messages: list[dict] = [{"role": "system", "content": system}, {"role": "user", "content": user}]
            cost, tokens, tool_used, tool_results, model = 0.0, 0, False, [], None
            for step in range(4):
                r = await self.hub.chat(role, messages, tools=tools if step < 3 else None,
                                        max_tokens=600 if level == 0 else 1000, exclude=exclude,
                                        temperature=0.2)
                cost += r.cost
                tokens += r.input_tokens + r.output_tokens
                model = r.model_label
                if r.tool_calls:
                    messages.append(r.raw_message)
                    for i, tc in enumerate(r.tool_calls):
                        out = await self.run_tool(run, f"{gid}_tool{step}{i}", tc, gid, level)
                        tool_results.append(out)
                        messages.append({"role": "tool", "tool_call_id": tc.get("id", f"call_{i}"),
                                         "name": tc["function"]["name"], "content": out})
                    tool_used = True
                    continue
                return NodeOut(GenResult(r.text, model, tool_used, tool_results), cost=cost, tokens=tokens,
                               model=model, preview=r.text,
                               detail={"fallbacks": r.fallbacks} if r.fallbacks else {})
            raise ProviderError("tool loop did not converge")

        return await run.node(gid, role_label, "generate", deps, fn, level=level,
                              model=_label(self.hub.primary(role, exclude)), edge=edge)

    async def run_tool(self, run, tid, tc, parent, level) -> str:
        name = tc["function"]["name"]
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {"expression": tc["function"].get("arguments", "")}

        async def fn():
            try:
                if name == "calculator":
                    expr = str(args.get("expression", ""))
                    val = calculator.calculate(expr)
                    out = f"{expr} = {val}"
                elif name == "current_datetime":
                    out = web.now_info()
                else:
                    out = f"unknown tool {name}"
            except Exception as e:
                out = f"error: {str(e)[:160]}"
            return NodeOut(out, preview=out)

        label = "Calculator" if name == "calculator" else "Date/time"
        return await run.node(tid, label, "tool", [parent], fn, level=level)

    async def judge(self, run, level, query, context, answer, gid) -> tuple[float, str]:
        async def fn():
            prompt = JUDGE_PROMPT.format(question=query, answer=answer[:4000],
                                         context=f"\nCONTEXT:\n{context[:3000]}\n" if context else "")
            r = await self.hub.chat("judge", [{"role": "user", "content": prompt}], temperature=0, max_tokens=150)
            score = cf.parse_score(r.text, "SCORE")
            issues = cf.parse_issues(r.text)
            score = 0.5 if score is None else score
            if issues.lower().strip(". ") == "none":
                issues = ""
            return NodeOut((score, issues), cost=r.cost, tokens=r.input_tokens + r.output_tokens,
                           model=r.model_label, preview=f"score {score:.2f}" + (f" — {issues}" if issues else ""))

        return await run.node(f"judge_L{level}", "Confidence judge", "judge", [gid], fn, level=level,
                              model=_label(self.hub.primary("judge")))


def _const(out: NodeOut):
    async def f():
        return out
    return f


def _label(spec) -> str | None:
    return spec.label if spec else None
