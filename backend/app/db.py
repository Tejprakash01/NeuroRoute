"""Persistence for traces and optimizer statistics.

Uses Postgres when DATABASE_URL is set (e.g. Render Postgres / Neon), otherwise a local SQLite file.
SQL is written once with '?' placeholders and portable upserts (ON CONFLICT ... DO ...), which both
engines support.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from decimal import Decimal

from app.config import DB_PATH

log = logging.getLogger("neuroroute.db")

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL.startswith("postgres://"):  # some providers still hand out the legacy scheme
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]
BACKEND = "postgres" if DATABASE_URL else "sqlite"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
  id TEXT PRIMARY KEY, ts {f}, query TEXT, strategy TEXT, mode TEXT, category TEXT, risk TEXT,
  complexity {f}, start_level INTEGER, final_level INTEGER, levels_run INTEGER, confidence {f},
  cost {f}, latency_ms {f}, tokens INTEGER, stop_reason TEXT, models TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS bandit (
  category TEXT, level INTEGER, success {f}, failure {f}, cost_ema {f}, latency_ema {f}, n INTEGER,
  PRIMARY KEY (category, level)
);
CREATE INDEX IF NOT EXISTS traces_ts ON traces (ts);
"""

_lock = threading.Lock()

if BACKEND == "postgres":
    from psycopg.rows import dict_row
    from psycopg_pool import ConnectionPool

    _pool = ConnectionPool(
        DATABASE_URL, min_size=1, max_size=4, open=True, timeout=15,
        kwargs={"autocommit": True, "row_factory": dict_row},
        check=ConnectionPool.check_connection,  # transparently replaces connections dropped while idle
    )
    with _pool.connection() as c:
        for stmt in _SCHEMA.format(f="DOUBLE PRECISION").split(";"):
            if stmt.strip():
                c.execute(stmt)
    log.info("persistence: Postgres")
else:
    _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.executescript(_SCHEMA.format(f="REAL"))
    log.info("persistence: SQLite at %s", DB_PATH)


def close() -> None:
    if BACKEND == "postgres":
        _pool.close()


def _clean(row: dict) -> dict:
    return {k: float(v) if isinstance(v, Decimal) else v for k, v in row.items()}


def query(sql: str, args=()) -> list[dict]:
    if BACKEND == "postgres":
        with _pool.connection() as c:
            return [_clean(r) for r in c.execute(sql.replace("?", "%s"), args).fetchall()]
    with _lock:
        return [dict(r) for r in _conn.execute(sql, args).fetchall()]


def execute(sql: str, args=()) -> None:
    if BACKEND == "postgres":
        with _pool.connection() as c:
            c.execute(sql.replace("?", "%s"), args)
        return
    with _lock:
        _conn.execute(sql, args)
        _conn.commit()


def save_trace(t: dict) -> None:
    execute(
        "INSERT INTO traces VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT (id) DO NOTHING",
        (t["id"], time.time(), t["query"][:500], t["strategy"], t["mode"], t.get("category"), t.get("risk"),
         t.get("complexity"), t.get("start_level"), t.get("final_level"), t.get("levels_run"),
         t.get("confidence"), t["cost"], t["latency_ms"], t["tokens"], t["stop_reason"],
         json.dumps(t.get("models", [])), t.get("source", "ui")),
    )


def upsert_bandit(category: str, level: int, success: float, failure: float, cost_ema: float,
                  latency_ema: float, n: int) -> None:
    execute(
        "INSERT INTO bandit VALUES (?,?,?,?,?,?,?) ON CONFLICT (category, level) DO UPDATE SET "
        "success=excluded.success, failure=excluded.failure, cost_ema=excluded.cost_ema, "
        "latency_ema=excluded.latency_ema, n=excluded.n",
        (category, level, float(success), float(failure), float(cost_ema), float(latency_ema), int(n)),
    )
