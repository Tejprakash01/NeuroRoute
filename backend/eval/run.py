"""Benchmark: NeuroRoute (adaptive) vs fixed pipelines on a labelled dataset.

Usage (from backend/):
  python -m eval.run                         # all strategies, resumable
  python -m eval.run --strategies adaptive fixed_small --limit 20
  python -m eval.run --summary-only          # recompute summary.json from cached runs

Results are cached per item in eval/results/runs/<strategy>.jsonl, so free-tier rate limits
can be spread across several invocations. Writes eval/results/summary.json for the UI.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import time
from datetime import datetime, timezone

import numpy as np

from app.config import EVAL_DIR
from app.core.engine import STRATEGIES, Engine, RunRequest
from app.core.estimator import Estimator
from app.core.optimizer import Optimizer
from app.providers.hub import ModelHub
from app.rag.index import KBIndex

RESULTS = EVAL_DIR / "results"
RUNS = RESULTS / "runs"
ORDER = ["adaptive", "fixed_small", "fixed_large", "fixed_full", "adaptive_warm"]
LABELS = {**{k: v.label for k, v in STRATEGIES.items()}, "adaptive_warm": "NeuroRoute (warm, 2nd pass)"}

GRADER_PROMPT = """You are grading an AI assistant's answer against a rubric. Be fair but strict.
QUESTION: {q}
RUBRIC (what a passing answer must do): {rubric}
ANSWER:
{a}

Does the answer satisfy the rubric? Reply with exactly one word: PASS or FAIL."""


def load_dataset():
    return json.loads((EVAL_DIR / "dataset.json").read_text(encoding="utf-8"))


NUM_RE = re.compile(r"-?\$?\d[\d,]*(?:\.\d+)?")


def _numbers(text: str) -> list[float]:
    out = []
    for m in NUM_RE.findall(text):
        try:
            out.append(float(m.replace("$", "").replace(",", "")))
        except ValueError:
            pass
    return out


async def grade(item: dict, answer: str, hub: ModelHub) -> bool:
    a = answer or ""
    g = item["grade"]
    if g == "contains":
        return any(s.lower() in a.lower() for s in item["any"])
    if g == "contains_all":
        return all(s.lower() in a.lower() for s in item["all"])
    if g == "regex":
        flags = 0 if item.get("case") else re.I
        return re.search(item["pattern"], a, flags | re.M) is not None
    if g == "number":
        target, tol = float(item["value"]), float(item.get("tol", 1e-6))
        tol = max(tol, abs(target) * 1e-6)
        bold = " ".join(re.findall(r"\*\*(.+?)\*\*", a))
        tail = a[-300:]
        return any(abs(n - target) <= tol for n in _numbers(bold + " " + tail))
    if g == "judge":
        prompt = GRADER_PROMPT.format(q=item["query"], rubric=item["rubric"], a=a[:3500])
        for _ in range(2):
            try:
                r = await hub.chat("grader", [{"role": "user", "content": prompt}], temperature=0, max_tokens=10)
                return "PASS" in r.text.upper()
            except Exception:
                await asyncio.sleep(5)
        return False
    raise ValueError(g)


def load_cached(name: str) -> dict[str, dict]:
    p = RUNS / f"{name}.jsonl"
    if not p.exists():
        return {}
    rows = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    return {r["id"]: r for r in rows}


async def run_one(name: str, it: dict, engine: Engine, hub: ModelHub, mode: str, f) -> None:
    strategy = "adaptive" if name.startswith("adaptive") else name
    t0 = time.time()
    waited = hub.wait_s
    try:
        tr = await engine.run_sync(RunRequest(query=it["query"], mode=mode, strategy=strategy,
                                              learn=True, source="eval"))
    except Exception as e:
        print(f"  {name:13s} {it['id']} ERROR {str(e)[:120]} — skipped (rerun later)")
        await asyncio.sleep(3)
        return
    queue_ms = (hub.wait_s - waited) * 1000
    ok = await grade(it, tr["answer"], hub)
    row = {"id": it["id"], "category": it["category"], "correct": ok, "answer": tr["answer"][:1500],
           "cost": tr["cost"],
           # free-tier rate-limit queueing is excluded so strategies are compared on compute time
           "latency_ms": max(tr["latency_ms"] - queue_ms, 0.0), "raw_latency_ms": tr["latency_ms"],
           "queue_ms": queue_ms, "tokens": tr["tokens"],
           "confidence": tr["confidence"], "start_level": tr["start_level"],
           "final_level": tr["final_level"], "levels_run": tr["levels_run"],
           "stop_reason": tr["stop_reason"], "models": tr["models"], "pred_category": tr["category"]}
    f.write(json.dumps(row) + "\n")
    f.flush()
    print(f"  {name:13s} {it['id']:4s} {'✓' if ok else '✗'} L{tr['start_level']}→L{tr['final_level']} "
          f"{row['latency_ms']:7.0f}ms (+{queue_ms:5.0f} queued) ${tr['cost']:.5f} conf={tr['confidence']} "
          f"[{', '.join(tr['models'])[:70]}] ({time.time()-t0:.1f}s)")


async def run_strategies(names: list[str], engine: Engine, hub: ModelHub, items: list[dict], mode: str) -> None:
    """Interleaved: each question goes through every strategy before the next question, so free-tier
    daily quotas running out affect all strategies equally (instead of penalising whichever runs last).
    adaptive_warm is a second pass over the whole set after the cold adaptive pass has learned."""
    RUNS.mkdir(parents=True, exist_ok=True)
    first = [n for n in names if n != "adaptive_warm"]
    files = {n: open(RUNS / f"{n}.jsonl", "a", encoding="utf-8") for n in names}
    try:
        cached = {n: load_cached(n) for n in first}
        todo = [it for it in items if any(it["id"] not in cached[n] for n in first)]
        print(f"\n=== {', '.join(first)}: {len(todo)} questions to run")
        for i, it in enumerate(todo, 1):
            print(f"[{i}/{len(todo)}] {it['id']} ({it['category']}): {it['query'][:70]}")
            for n in first:
                if it["id"] not in cached[n]:
                    await run_one(n, it, engine, hub, mode, files[n])
        if "adaptive_warm" in names:
            done = load_cached("adaptive_warm")
            warm = [it for it in items if it["id"] not in done]
            print(f"\n=== adaptive_warm (second pass, learned policy): {len(warm)} to run")
            for i, it in enumerate(warm, 1):
                await run_one("adaptive_warm", it, engine, hub, mode, files["adaptive_warm"])
    finally:
        for f in files.values():
            f.close()


def summarize(items: list[dict]) -> dict:
    ids = {it["id"] for it in items}
    cats = sorted({it["category"] for it in items}, key=lambda c: [it["category"] for it in items].index(c))
    data = {n: {k: v for k, v in load_cached(n).items() if k in ids} for n in ORDER}
    data = {n: d for n, d in data.items() if d}
    # compare strategies only on items every strategy has completed
    common = set.intersection(*[set(d) for d in data.values()]) if data else set()
    strategies, by_cat = [], {c: {"category": c} for c in cats}
    for n, d in data.items():
        rows = [d[i] for i in common]
        if not rows:
            continue
        lat = np.array([r["latency_ms"] for r in rows])
        mix: dict[str, float] = {}
        for r in rows:
            mix[str(r["final_level"])] = mix.get(str(r["final_level"]), 0) + 1 / len(rows)
        strategies.append({
            "strategy": n, "label": LABELS[n], "n": len(rows),
            "accuracy": float(np.mean([r["correct"] for r in rows])),
            "avg_cost": float(np.mean([r["cost"] for r in rows])),
            "cost_per_1k": float(np.mean([r["cost"] for r in rows]) * 1000),
            "avg_latency_ms": float(lat.mean()), "p95_latency_ms": float(np.percentile(lat, 95)),
            "avg_tokens": float(np.mean([r["tokens"] for r in rows])),
            "escalation_rate": float(np.mean([r["levels_run"] > 1 for r in rows])),
            "level_mix": {k: round(v, 4) for k, v in mix.items()},
        })
        for c in cats:
            cr = [r for r in rows if r["category"] == c]
            if cr:
                by_cat[c][n] = float(np.mean([r["correct"] for r in cr]))

    out = {"generated_at": datetime.now(timezone.utc).isoformat(), "n_items": len(common), "mode": "balanced",
           "strategies": strategies, "by_category": list(by_cat.values()), "notes": [
               "Shadow cost = real token usage × published paid price per model (runs use free tiers).",
               "Answers graded automatically: exact match / numeric tolerance / regex, and an LLM rubric grader for open-ended items.",
               "Vision, voice and fresh-web requests are demonstrated live but not part of this scored set.",
           ]}
    s = {r["strategy"]: r for r in strategies}
    if "adaptive" in s and "fixed_full" in s:
        a, b = s["adaptive"], s["fixed_full"]
        out["headline"] = {"vs": "fixed_full", "accuracy": a["accuracy"], "baseline_accuracy": b["accuracy"],
                           "cost_reduction": 1 - a["avg_cost"] / b["avg_cost"] if b["avg_cost"] else 0,
                           "latency_reduction": 1 - a["avg_latency_ms"] / b["avg_latency_ms"]}
    if "adaptive" in data:
        rows = [data["adaptive"][i] for i in common if data["adaptive"][i]["confidence"] is not None]
        bins = [(0, 0.5), (0.5, 0.7), (0.7, 0.8), (0.8, 0.9), (0.9, 1.01)]
        cal, ece = [], 0.0
        for lo, hi in bins:
            br = [r for r in rows if lo <= r["confidence"] < hi]
            if br:
                ac = float(np.mean([r["correct"] for r in br]))
                cf = float(np.mean([r["confidence"] for r in br]))
                cal.append({"bin": f"{lo:.1f}–{min(hi, 1):.1f}", "avg_conf": cf, "accuracy": ac, "n": len(br)})
                ece += len(br) / max(len(rows), 1) * abs(ac - cf)
        out["calibration"], out["ece"] = cal, round(ece, 4)
    if not common:
        print("No completed runs to summarise yet.")
        return out
    RESULTS.mkdir(parents=True, exist_ok=True)
    (RESULTS / "summary.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def print_summary(out: dict) -> None:
    print(f"\nCompared on {out['n_items']} items")
    print(f"{'strategy':32s} {'acc':>6s} {'$/1k':>8s} {'avg ms':>8s} {'p95 ms':>8s} {'tokens':>7s}")
    for r in out["strategies"]:
        print(f"{r['label']:32s} {r['accuracy']*100:5.1f}% {r['cost_per_1k']:8.4f} {r['avg_latency_ms']:8.0f} "
              f"{r['p95_latency_ms']:8.0f} {r['avg_tokens']:7.0f}")
    if out.get("headline"):
        h = out["headline"]
        print(f"\nvs fixed full pipeline: accuracy {h['accuracy']*100:.1f}% vs {h['baseline_accuracy']*100:.1f}%, "
              f"cost −{h['cost_reduction']*100:.0f}%, latency −{h['latency_reduction']*100:.0f}%")


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategies", nargs="*", default=ORDER)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--mode", default="balanced")
    ap.add_argument("--summary-only", action="store_true")
    ap.add_argument("--keep-optimizer", action="store_true", help="don't reset the bandit before the cold adaptive pass")
    args = ap.parse_args()
    items = load_dataset()[: args.limit] if args.limit else load_dataset()
    if not args.summary_only:
        hub = ModelHub()
        hub.patience = 70  # benchmarks wait out rate limits instead of silently falling back
        kb = KBIndex()
        await kb.build_embeddings(hub)
        opt = Optimizer(seed=0)
        engine = Engine(hub, kb, Estimator(kb), opt)
        if "adaptive" in args.strategies and not args.keep_optimizer and not load_cached("adaptive"):
            opt.reset()
        await run_strategies(args.strategies, engine, hub, items, args.mode)
        (RESULTS / "optimizer_state.json").write_text(json.dumps(opt.table(), indent=2), encoding="utf-8")
        await hub.client.aclose()
    print_summary(summarize(items))


if __name__ == "__main__":
    asyncio.run(main())
