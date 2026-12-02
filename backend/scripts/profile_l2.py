"""Print per-node timings for a few L2 requests (where does the time go?).

Usage (from backend/, keys in .env):  python -m scripts.profile_l2
"""
import asyncio
import json

from app.core.engine import Engine, RunRequest
from app.core.estimator import Estimator
from app.core.optimizer import Optimizer
from app.providers.hub import ModelHub
from app.rag.index import KBIndex

QUERIES = [
    "My 4-year-old has a fever of 39.5°C. Can I give ibuprofen and paracetamol together?",
    "I feel fine now. Can I stop taking my blood pressure medication?",
    "My landlord kept my whole deposit without giving a reason. What are my options?",
    "Compare event sourcing and CRUD for a banking ledger. Which would you choose and why?",
]


async def main():
    hub = ModelHub()
    kb = KBIndex()
    await kb.build_embeddings(hub)
    engine = Engine(hub, kb, Estimator(kb), Optimizer())
    for q in QUERIES:
        tr = await engine.run_sync(RunRequest(query=q, force_level=2, learn=False, source="profile"))
        print(f"\n{q[:70]}\n  total {tr['latency_ms']:.0f} ms, conf {tr['confidence']}, {tr['stop_reason']}")
        for n in tr["nodes"]:
            if n.get("end") is not None:
                print(f"  {n['id']:16s} {str(n.get('model'))[:34]:34s} {n['start']:7.0f} → {n['end']:7.0f}  "
                      f"({n['end'] - n['start']:6.0f} ms) {n['status']}")
    await hub.client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
