"""Tiny SQLite persistence for traces and optimizer statistics."""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from app.config import DB_PATH

_lock = threading.Lock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.executescript(
    """
CREATE TABLE IF NOT EXISTS traces (
  id TEXT PRIMARY KEY, ts REAL, query TEXT, strategy TEXT, mode TEXT, category TEXT, risk TEXT,
  complexity REAL, start_level INTEGER, final_level INTEGER, levels_run INTEGER, confidence REAL,
  cost REAL, latency_ms REAL, tokens INTEGER, stop_reason TEXT, models TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS bandit (
  category TEXT, level INTEGER, success REAL, failure REAL, cost_ema REAL, latency_ema REAL, n INTEGER,
  PRIMARY KEY (category, level)
);
"""
)


def save_trace(t: dict) -> None:
    with _lock:
        _conn.execute(
            "INSERT OR REPLACE INTO traces VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (t["id"], time.time(), t["query"][:500], t["strategy"], t["mode"], t.get("category"), t.get("risk"),
             t.get("complexity"), t.get("start_level"), t.get("final_level"), t.get("levels_run"),
             t.get("confidence"), t["cost"], t["latency_ms"], t["tokens"], t["stop_reason"],
             json.dumps(t.get("models", [])), t.get("source", "ui")),
        )
        _conn.commit()


def query(sql: str, args=()) -> list[dict]:
    with _lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def execute(sql: str, args=()) -> None:
    with _lock:
        _conn.execute(sql, args)
        _conn.commit()
