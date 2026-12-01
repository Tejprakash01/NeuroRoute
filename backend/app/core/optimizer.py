"""Self-optimizing router policy.

For every (category, level) we keep a Beta posterior over "this level alone was sufficient"
(final confidence >= threshold). The starting level for a new request is chosen by Thompson
sampling: the cheapest level whose sampled success probability clears TARGET. We also keep
EMAs of observed cost and latency per level, which the escalation controller uses to decide
whether the next level still fits in the request's budget.
"""
from __future__ import annotations

import numpy as np

from app import db
from app.core.features import CATEGORIES

TARGET = 0.65
ALPHA = 0.2  # EMA factor
DEFAULT_COST = {0: 0.00006, 1: 0.0012, 2: 0.0045}
DEFAULT_LATENCY = {0: 900.0, 1: 2500.0, 2: 6500.0}


class Optimizer:
    def __init__(self, seed: int | None = None):
        self.rng = np.random.default_rng(seed)

    def _row(self, category: str, level: int) -> dict | None:
        r = db.query("SELECT * FROM bandit WHERE category=? AND level=?", (category, level))
        return r[0] if r else None

    @staticmethod
    def prior(level: int, suggested: int) -> tuple[float, float]:
        return (3.0, 1.0) if level >= suggested else (1.0, 2.0)

    def choose_start(self, category: str, suggested: int, floor: int, max_level: int):
        details = []
        chosen = max_level
        for lvl in range(floor, max_level + 1):
            a0, b0 = self.prior(lvl, suggested)
            row = self._row(category, lvl)
            s, f = (row["success"], row["failure"]) if row else (0.0, 0.0)
            sample = float(self.rng.beta(a0 + s, b0 + f))
            details.append({"level": lvl, "alpha": a0 + s, "beta": b0 + f,
                            "mean": round((a0 + s) / (a0 + s + b0 + f), 3), "sample": round(sample, 3)})
            if sample >= TARGET:
                chosen = lvl
                break
        return chosen, details

    def estimate(self, level: int) -> tuple[float, float]:
        row = self._row("*", level)
        if row and row["n"] >= 3:
            return row["cost_ema"], row["latency_ema"]
        return DEFAULT_COST[level], DEFAULT_LATENCY[level]

    def update(self, category: str, level: int, success: bool, cost: float, latency: float) -> None:
        for cat in (category, "*"):
            row = self._row(cat, level)
            if row is None:
                db.execute("INSERT INTO bandit VALUES (?,?,?,?,?,?,?)",
                           (cat, level, float(success), float(not success), cost, latency, 1))
            else:
                db.execute(
                    "UPDATE bandit SET success=?, failure=?, cost_ema=?, latency_ema=?, n=? WHERE category=? AND level=?",
                    (row["success"] + success, row["failure"] + (not success),
                     (1 - ALPHA) * row["cost_ema"] + ALPHA * cost,
                     (1 - ALPHA) * row["latency_ema"] + ALPHA * latency, row["n"] + 1, cat, level))

    def table(self) -> dict:
        from app.core.estimator import CATEGORY_LABELS, LEVEL_CUTS, BASE_COMPLEXITY

        rows = {(r["category"], r["level"]): r for r in db.query("SELECT * FROM bandit")}
        out = []
        for cat in CATEGORIES:
            suggested = 0 if BASE_COMPLEXITY[cat] * 0.6 < LEVEL_CUTS[0] else 1
            levels = []
            for lvl in range(3):
                a0, b0 = self.prior(lvl, suggested)
                r = rows.get((cat, lvl))
                s, f, n = (r["success"], r["failure"], r["n"]) if r else (0, 0, 0)
                levels.append({"level": lvl, "observations": n, "success": s, "failure": f,
                               "p_sufficient": round((a0 + s) / (a0 + s + b0 + f), 3)})
            preferred = next((l["level"] for l in levels if l["p_sufficient"] >= TARGET), 2)
            out.append({"category": cat, "label": CATEGORY_LABELS[cat], "levels": levels,
                        "preferred_start": preferred})
        glob = []
        for lvl in range(3):
            c, l = self.estimate(lvl)
            glob.append({"level": lvl, "cost_ema": c, "latency_ema": l})
        return {"categories": out, "levels": glob, "target": TARGET}

    def reset(self) -> None:
        db.execute("DELETE FROM bandit")

    def seed_from(self, path) -> bool:
        """Warm-start an empty policy from a snapshot (e.g. learned during the benchmark run)."""
        import json

        if db.query("SELECT 1 FROM bandit LIMIT 1") or not path.exists():
            return False
        snap = json.loads(path.read_text(encoding="utf-8"))
        glob = {g["level"]: g for g in snap.get("levels", [])}
        for c in snap.get("categories", []):
            for l in c["levels"]:
                if l["observations"]:
                    g = glob.get(l["level"], {})
                    db.execute("INSERT OR REPLACE INTO bandit VALUES (?,?,?,?,?,?,?)",
                               (c["category"], l["level"], l["success"], l["failure"],
                                g.get("cost_ema", DEFAULT_COST[l["level"]]),
                                g.get("latency_ema", DEFAULT_LATENCY[l["level"]]), l["observations"]))
        for lvl, g in glob.items():
            n = sum(l["observations"] for c in snap.get("categories", []) for l in c["levels"] if l["level"] == lvl)
            db.execute("INSERT OR REPLACE INTO bandit VALUES (?,?,?,?,?,?,?)",
                       ("*", lvl, 0, 0, g["cost_ema"], g["latency_ema"], max(n, 3)))
        return True
