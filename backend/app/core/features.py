"""Feature extraction shared by estimator training and inference (no heavy deps)."""
from __future__ import annotations

import math
import re

CATEGORIES = ["simple", "factual", "kb", "current", "math", "reasoning", "code", "high_risk", "creative"]

WORD_RE = re.compile(r"[a-z]+|\d+")

LEX = {
    "math": r"\b(calculate|compute|how many|how much|total|percent|percentage|sum|average|mean|solve|equation|"
            r"integral|derivative|probability|ratio|interest|multiply|divide|area|volume|perimeter|speed|"
            r"km/h|mph|discount|profit|cost|remaining|left over|twice|half|times as)\b",
    "code": r"(```|\b(code|function|python|javascript|typescript|java|sql|query|bug|error|exception|regex|"
            r"compile|api|class|algorithm|recursion|react|docker|git|stack trace|null pointer|refactor|"
            r"big-o|complexity of|implement|script|endpoint|database|json)\b|\w+\(\))",
    "medical": r"\b(dose|dosage|symptom|symptoms|pain|medication|medicine|mg|pregnant|pregnancy|diagnos\w*|chest|"
               r"overdose|antibiotic|ibuprofen|paracetamol|insulin|blood pressure|fever|allerg\w*|rash|"
               r"surgery|doctor|disease|depress\w*|suicid\w*|infection|vaccine|heart|lump)\b",
    "legal": r"\b(lawsuit|legal|illegal|contract|sue|court|visa|tax|taxes|liability|evict\w*|landlord|"
             r"divorce|custody|lawyer|attorney|copyright|patent|fired|terminate|immigration|gdpr|nda)\b",
    "finance": r"\b(invest\w*|loan|mortgage|stock|stocks|crypto|bitcoin|retirement|debt|401k|savings|"
               r"portfolio|bankrupt\w*|credit score|etf|pension|leverage|margin)\b",
    "recency": r"\b(latest|today|current|currently|this week|this month|news|recent|recently|now|right now|"
               r"2025|2026|price of|weather|score|yesterday|tonight|upcoming|trending|live|who won|stock price)\b",
    "multistep": r"\b(compare|comparison|why|step by step|analy[sz]e|pros and cons|trade-?offs?|evaluate|design|"
                 r"plan|difference between|implications|strategy|critique|assess|justify|reason|derive|prove|"
                 r"in detail|explain how|walk me through|what would happen)\b",
    "creative": r"\b(poem|story|haiku|slogan|lyrics|joke|limerick|tagline|song|fiction|rap|sonnet|creative|"
                r"imagine|write a|tweet|caption)\b",
    "greeting": r"^(hi|hello|hey|thanks|thank you|good morning|good night|how are you|yo|sup|ok|okay|cool)\b",
    "personal": r"\b(should i|can i|my|i have|i am|i'm|am i|is it safe)\b",
    "datetime": r"\b(today|date|time is it|what day|weekday|tomorrow|current time)\b",
    "company": r"\b(our company|company policy|policy|handbook|our office|my manager|reimburs\w*|expense\w*|"
               r"leave|vacation|pto|warranty|support hours|firmware|drone|payload|restocking|probation|"
               r"notice period|stipend|onboarding|hr)\b",
}
LEX_RE = {k: re.compile(v, re.I) for k, v in LEX.items()}

DENSE_NAMES = ["len", "has_num", "multi_num", "math_op", "math_kw", "code_kw", "medical", "legal", "finance",
               "recency", "multistep", "creative", "greeting", "personal", "company", "kb_score", "has_image",
               "has_audio", "multi_q"]


def words(text: str) -> list[str]:
    toks = WORD_RE.findall(text.lower())
    return ["<num>" if t.isdigit() else t for t in toks]


def ngrams(text: str) -> list[str]:
    w = words(text)
    return w + [f"{a}_{b}" for a, b in zip(w, w[1:])]


def dense(text: str, kb_score: float, has_image: bool = False, has_audio: bool = False) -> dict[str, float]:
    t = text.strip()
    nums = re.findall(r"\d+(?:\.\d+)?", t)
    n_words = len(t.split())
    return {
        "len": min(math.log1p(n_words) / math.log1p(80), 1.0),
        "has_num": float(bool(nums)),
        "multi_num": float(len(nums) >= 2),
        "math_op": float(bool(re.search(r"\d\s*[+\-*/^=×÷%]\s*\d|[=^]", t))),
        "math_kw": min(len(LEX_RE["math"].findall(t)) / 2, 1.0),
        "code_kw": min(len(LEX_RE["code"].findall(t)) / 2, 1.0),
        "medical": min(len(LEX_RE["medical"].findall(t)) / 2, 1.0),
        "legal": min(len(LEX_RE["legal"].findall(t)) / 2, 1.0),
        "finance": min(len(LEX_RE["finance"].findall(t)) / 2, 1.0),
        "recency": min(len(LEX_RE["recency"].findall(t)) / 2, 1.0),
        "multistep": min(len(LEX_RE["multistep"].findall(t)) / 2, 1.0),
        "creative": min(len(LEX_RE["creative"].findall(t)) / 2, 1.0),
        "greeting": float(bool(LEX_RE["greeting"].search(t.lower()))),
        "personal": float(bool(LEX_RE["personal"].search(t))),
        "company": min(len(LEX_RE["company"].findall(t)) / 2, 1.0),
        "kb_score": kb_score,
        "has_image": float(has_image),
        "has_audio": float(has_audio),
        "multi_q": float(t.count("?") > 1),
    }
