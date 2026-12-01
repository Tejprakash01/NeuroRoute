"""Confidence estimation: several cheap and expensive signals fused into one calibrated score."""
from __future__ import annotations

import re

from app.rag.index import tokenize

HEDGES = [
    r"\bi('m| am) not (sure|certain)\b", r"\bi don'?t know\b", r"\bi cannot (determine|verify|confirm)\b",
    r"\bas of my (last|knowledge)\b", r"\bmy knowledge cutoff\b", r"\bi (do not|don't) have (access|information)\b",
    r"\bit'?s unclear\b", r"\bpossibly\b", r"\bmight be\b", r"\bnot enough information\b",
    r"\bcontext does not (contain|mention|provide)\b", r"\bunable to\b", r"\bi'?m unable\b",
    r"\bno information\b", r"\bcannot be determined\b",
]
HEDGE_RE = [re.compile(h, re.I) for h in HEDGES]

WEIGHTS = {"judge": 0.55, "verifier": 0.6, "agreement": 0.25, "grounding": 0.15, "hedge": 0.15, "tool": 0.15}


def hedge_score(answer: str) -> float:
    hits = sum(1 for r in HEDGE_RE if r.search(answer))
    return max(0.0, 1.0 - 0.35 * hits)


def grounding_score(answer: str, context: str) -> float:
    """Share of the answer's content words that appear in the retrieved evidence."""
    a = set(tokenize(answer))
    if not a or not context:
        return 0.0
    c = set(tokenize(context))
    overlap = len(a & c) / len(a)
    return min(1.0, overlap / 0.6)  # 60% overlap already counts as fully grounded


def parse_score(text: str, label: str) -> float | None:
    m = re.search(rf"{label}\s*[:=]\s*\**\s*(\d+(?:\.\d+)?)", text, re.I)
    if not m:
        return None
    return max(0.0, min(float(m.group(1)), 10.0)) / 10.0


def parse_issues(text: str) -> str:
    m = re.search(r"ISSUES\s*:\s*(.+)", text, re.I)
    return m.group(1).strip()[:300] if m else ""


def parse_final(text: str) -> str:
    m = re.search(r"FINAL ANSWER\s*:\s*\n?(.*)", text, re.I | re.S)
    return m.group(1).strip() if m else ""


def combine(signals: dict[str, float]) -> float:
    if not signals:
        return 0.5
    num = sum(WEIGHTS[k] * v for k, v in signals.items() if k in WEIGHTS)
    den = sum(WEIGHTS[k] for k in signals if k in WEIGHTS)
    score = num / den if den else 0.5
    # hard caps: an explicit "I don't know" or a judge rejection dominates
    if signals.get("hedge", 1) < 0.5:
        score = min(score, 0.55)
    for k in ("judge", "verifier"):
        if k in signals and signals[k] <= 0.3:
            score = min(score, 0.4)
    return round(score, 3)
