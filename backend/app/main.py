from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app import db
from app.config import EVAL_DIR, STATIC_DIR
from app.core.engine import MODES, STRATEGIES, THRESHOLDS, LEVEL_NAMES, Engine, RunRequest
from app.core.estimator import CATEGORY_LABELS, Estimator
from app.core.optimizer import Optimizer
from app.providers.hub import ModelHub
from app.rag.index import KBIndex
from app.security import cors_origins, guard, require_admin

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("neuroroute")

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub = ModelHub()
    kb = KBIndex()
    est = Estimator(kb)
    opt = Optimizer()
    if opt.seed_from(EVAL_DIR / "results" / "optimizer_state.json"):
        log.info("optimizer warm-started from benchmark snapshot")
    state.update(hub=hub, kb=kb, estimator=est, optimizer=opt, engine=Engine(hub, kb, est, opt))
    asyncio.create_task(kb.build_embeddings(hub))
    log.info("NeuroRoute ready. providers=%s kb=%s", hub.provider_status(), kb.stats())
    yield
    await hub.client.aclose()
    db.close()


app = FastAPI(title="NeuroRoute", version="1.0.0", lifespan=lifespan)
app.middleware("http")(guard)
app.add_middleware(CORSMiddleware, allow_origins=cors_origins(), allow_methods=["GET", "POST"],
                   allow_headers=["Content-Type", "X-Admin-Token"])


@app.exception_handler(RequestValidationError)
async def invalid_request(_: Request, exc: RequestValidationError):
    # don't echo the input back (it can be a multi-MB image)
    msg = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in exc.errors())
    return JSONResponse({"detail": msg}, status_code=422)


@app.get("/api/health")
def health():
    return {"status": "ok", "providers": state["hub"].provider_status(), "kb": state["kb"].stats(),
            "persistence": db.BACKEND}


@app.get("/api/config")
def config():
    hub: ModelHub = state["hub"]
    return {
        "modes": MODES, "thresholds": THRESHOLDS, "levels": LEVEL_NAMES,
        "strategies": {k: v.label for k, v in STRATEGIES.items()},
        "roles": hub.role_table(), "providers": hub.provider_status(),
        "estimator": state["estimator"].meta, "kb": state["kb"].stats(), "categories": CATEGORY_LABELS,
    }


class EstimateReq(BaseModel):
    query: str
    has_image: bool = False


@app.post("/api/estimate")
async def estimate(req: EstimateReq):
    """Classifier-only preview (no LLM call) used for live 'predicted route' hints while typing."""
    a = await state["estimator"].analyze(req.query, req.has_image, False, None)
    return a.model_dump()


@app.post("/api/route")
async def route(req: RunRequest):
    async def gen():
        async for ev in state["engine"].stream(req):
            yield f"data: {json.dumps(ev, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/route/sync")
async def route_sync(req: RunRequest):
    try:
        return await state["engine"].run_sync(req)
    except Exception as e:
        raise HTTPException(502, str(e)[:500])


@app.get("/api/metrics")
def metrics(source: str = "ui"):
    where = "WHERE source=?" if source != "all" else ""
    args = (source,) if source != "all" else ()
    by_strategy = db.query(
        f"""SELECT strategy, COUNT(*) n, AVG(latency_ms) latency, AVG(cost) cost, AVG(confidence) confidence,
            AVG(tokens) tokens, AVG(levels_run) levels FROM traces {where} GROUP BY strategy""", args)
    a_where = (where + " AND " if where else "WHERE ") + "strategy='adaptive'"
    by_level = db.query(f"SELECT final_level level, COUNT(*) n, AVG(latency_ms) latency, AVG(cost) cost "
                        f"FROM traces {a_where} GROUP BY final_level", args)
    by_category = db.query(f"SELECT category, COUNT(*) n, AVG(latency_ms) latency, AVG(cost) cost, "
                           f"AVG(final_level) avg_level, AVG(levels_run) levels FROM traces {a_where} "
                           f"GROUP BY category", args)
    stops = db.query(f"SELECT stop_reason, COUNT(*) n FROM traces {a_where} GROUP BY stop_reason", args)
    escal = db.query(f"SELECT AVG(CASE WHEN levels_run > 1 THEN 1.0 ELSE 0.0 END) rate FROM traces {a_where}", args)
    recent = db.query(f"SELECT id, ts, query, strategy, category, final_level, levels_run, confidence, cost, "
                      f"latency_ms, stop_reason, models FROM traces {where} ORDER BY ts DESC LIMIT 200", args)
    for r in recent:
        r["models"] = json.loads(r["models"] or "[]")
    return {"by_strategy": by_strategy, "by_level": by_level, "by_category": by_category, "stops": stops,
            "escalation_rate": (escal[0]["rate"] if escal and escal[0]["rate"] is not None else 0),
            "recent": recent}


@app.get("/api/optimizer")
def optimizer():
    return state["optimizer"].table()


@app.post("/api/optimizer/reset", dependencies=[Depends(require_admin)])
def optimizer_reset():
    """Forget live learning and go back to the policy learned during the benchmark (if present)."""
    opt: Optimizer = state["optimizer"]
    opt.reset()
    seeded = opt.seed_from(EVAL_DIR / "results" / "optimizer_state.json")
    return {"ok": True, "seeded_from_benchmark": seeded}


@app.get("/api/benchmark")
def benchmark():
    p = EVAL_DIR / "results" / "summary.json"
    if not p.exists():
        return JSONResponse({"available": False})
    return {"available": True, **json.loads(p.read_text(encoding="utf-8"))}


# ------------------------------------------------------------------ static frontend (production)
if STATIC_DIR.exists() and (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str):
        f = STATIC_DIR / path
        if path and f.is_file() and STATIC_DIR in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(STATIC_DIR / "index.html")
