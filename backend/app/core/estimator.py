"""Complexity & risk estimator.

Stage 1 (~1 ms): a softmax-regression classifier over n-gram + hand-crafted features, trained offline
on labelled prompts (scripts/train_estimator.py) and evaluated in pure numpy.
Stage 2 (only when stage 1 is unsure): a tiny LLM router call that returns JSON.
"""
from __future__ import annotations

import json
import re
import time

import numpy as np
from pydantic import BaseModel

from app.config import ESTIMATOR_WEIGHTS
from app.core.features import CATEGORIES, DENSE_NAMES, LEX_RE, dense, ngrams

BASE_COMPLEXITY = {"simple": 0.05, "factual": 0.2, "kb": 0.3, "current": 0.35, "math": 0.55,
                   "reasoning": 0.62, "code": 0.55, "high_risk": 0.85, "creative": 0.3}
CATEGORY_LABELS = {"simple": "Simple / chit-chat", "factual": "General knowledge", "kb": "Private knowledge base",
                   "current": "Fresh / web info", "math": "Math & quantitative", "reasoning": "Multi-step reasoning",
                   "code": "Programming", "high_risk": "High-risk advice", "creative": "Creative writing"}
LEVEL_CUTS = (0.3, 0.62)
ROUTER_THRESHOLD = 0.45


class Analysis(BaseModel):
    category: str
    category_label: str
    probs: dict[str, float]
    confidence: float
    complexity: float
    risk: str
    needs: dict[str, bool]
    kb_score: float
    suggested_level: int
    method: str
    reasons: list[str]
    latency_ms: float = 0.0
    cost: float = 0.0


class Estimator:
    def __init__(self, kb_index, path=ESTIMATOR_WEIGHTS):
        self.kb = kb_index
        w = json.loads(path.read_text(encoding="utf-8"))
        self.vocab: dict[str, int] = w["vocab"]
        self.W = np.asarray(w["W"], dtype=np.float32)  # (C, V+D)
        self.b = np.asarray(w["b"], dtype=np.float32)
        self.meta = w.get("meta", {})

    def vectorize(self, text: str, kb_score: float, has_image: bool, has_audio: bool):
        V = len(self.vocab)
        x = np.zeros(V + len(DENSE_NAMES), dtype=np.float32)
        for g in ngrams(text):
            j = self.vocab.get(g)
            if j is not None:
                x[j] = 1.0
        d = dense(text, kb_score, has_image, has_audio)
        x[V:] = [d[n] for n in DENSE_NAMES]
        return x, d

    def classify(self, text: str, kb_score: float, has_image=False, has_audio=False):
        x, d = self.vectorize(text, kb_score, has_image, has_audio)
        z = self.W @ x + self.b
        p = np.exp(z - z.max())
        p /= p.sum()
        return {c: float(p[i]) for i, c in enumerate(CATEGORIES)}, d

    async def analyze(self, text: str, has_image=False, has_audio=False, hub=None) -> Analysis:
        t0 = time.perf_counter()
        kb_score = self.kb.kb_relevance(text) if text else 0.0
        probs, d = self.classify(text or "describe this", kb_score, has_image, has_audio)
        method = "classifier"
        cost = 0.0
        reasons: list[str] = []
        top = max(probs, key=probs.get)
        conf = probs[top]
        if conf < ROUTER_THRESHOLD and hub is not None and text:
            routed = await self._llm_route(text, hub)
            if routed:
                cat, cx, cost = routed
                # blend: LLM router gets 60% weight
                probs = {c: 0.4 * probs[c] + (0.6 if c == cat else 0.0) for c in CATEGORIES}
                method = "classifier+llm_router"
                reasons.append(f"classifier unsure ({conf:.2f}) → LLM router chose '{cat}'")
                top = max(probs, key=probs.get)
                conf = probs[top]

        expected_base = sum(probs[c] * BASE_COMPLEXITY[c] for c in CATEGORIES)
        complexity = (0.6 * expected_base + 0.12 * d["len"] + 0.15 * d["multistep"]
                      + 0.13 * (1 - conf) + 0.08 * d["multi_q"] + 0.05 * d["has_image"])
        complexity = float(min(max(complexity, 0.0), 1.0))

        risk_lex = max(d["medical"], d["legal"], d["finance"])
        if probs["high_risk"] >= 0.4 or (risk_lex > 0 and d["personal"] and probs["high_risk"] >= 0.2):
            risk = "high"
        elif top in ("code", "math", "reasoning", "current") or risk_lex > 0:
            risk = "medium"
        else:
            risk = "low"

        needs = {
            "kb": kb_score >= 0.5 or (top == "kb" and kb_score >= 0.12) or probs["kb"] >= 0.6,
            "web": top == "current" or (d["recency"] >= 0.5 and top not in ("kb", "math", "code")),
            "calculator": top == "math" or (d["multi_num"] > 0 and d["math_kw"] > 0 and top != "kb"),
            "datetime": bool(LEX_RE["datetime"].search(text or "")),
            "vision": has_image,
            "audio": has_audio,
        }
        level = 0 if complexity < LEVEL_CUTS[0] else 1 if complexity < LEVEL_CUTS[1] else 2
        if risk == "high":
            level = 2

        reasons.append(f"category={top} (p={conf:.2f})")
        if kb_score >= 0.5:
            reasons.append(f"query matches private knowledge base (kb_score={kb_score:.2f})")
        if needs["web"]:
            reasons.append("needs fresh information → web evidence")
        if needs["calculator"]:
            reasons.append("quantitative → calculator tool offered")
        if risk != "low":
            reasons.append(f"{risk} risk")
        if has_image:
            reasons.append("image attached → vision model")

        return Analysis(
            category=top, category_label=CATEGORY_LABELS[top],
            probs={k: round(v, 3) for k, v in probs.items()}, confidence=round(conf, 3),
            complexity=round(complexity, 3), risk=risk, needs=needs, kb_score=round(kb_score, 3),
            suggested_level=level, method=method, reasons=reasons,
            latency_ms=(time.perf_counter() - t0) * 1000, cost=cost,
        )

    async def _llm_route(self, text: str, hub):
        prompt = (
            "Classify the user request into exactly one category: simple, factual, kb, current, math, reasoning, "
            "code, high_risk, creative. 'kb' = questions about the company Aerolark (its HR policies, expenses, "
            "drones, warranty). 'current' = needs up-to-date web info. 'high_risk' = medical, legal or financial "
            "advice for a person. Reply with JSON only: {\"category\": \"...\", \"complexity\": 0.0-1.0}\n\n"
            f"Request: {text[:600]}"
        )
        try:
            r = await hub.chat("router", [{"role": "user", "content": prompt}], temperature=0, max_tokens=40)
            m = re.search(r"\{.*?\}", r.text, re.S)
            j = json.loads(m.group(0)) if m else {}
            cat = j.get("category")
            if cat in CATEGORIES:
                return cat, float(j.get("complexity", 0.5)), r.cost
        except Exception:
            pass
        return None
