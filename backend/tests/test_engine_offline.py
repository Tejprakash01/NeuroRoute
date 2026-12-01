"""Tests that run without any API keys."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("q,cat", [
    ("hello!", "simple"),
    ("What is the capital of Australia?", "factual"),
    ("How many vacation days do I get?", "kb"),
    ("What does error E40 mean on the Skylark X2?", "kb"),
    ("A train covers 210 km in 3 hours. What's its speed in m/s?", "math"),
    ("Write a Python function that merges two sorted lists", "code"),
    ("I have chest pain and shortness of breath, what should I do?", "high_risk"),
    ("Write a haiku about rain", "creative"),
    ("What is the latest news about SpaceX?", "current"),
])
def test_estimator_categories(client, q, cat):
    r = client.post("/api/estimate", json={"query": q}).json()
    assert r["category"] == cat, r


def test_high_risk_goes_to_ensemble(client):
    r = client.post("/api/estimate", json={"query": "What dose of ibuprofen can I give my 4 year old?"}).json()
    assert r["risk"] == "high" and r["suggested_level"] == 2


def test_exact_tool_path(client):
    r = client.post("/api/route/sync", json={"query": "What is 1234 * 5678?", "learn": False, "source": "test"})
    t = r.json()
    assert t["stop_reason"] == "exact_tool"
    assert "7006652" in t["answer"]
    assert t["cost"] == 0


def test_optimizer_learns_and_persists(client):
    from app.core.optimizer import Optimizer

    opt = Optimizer(seed=1)
    opt.reset()
    for _ in range(12):  # L0 keeps failing for math, L1 keeps succeeding
        opt.update("math", 0, False, 0.00005, 800)
        opt.update("math", 1, True, 0.001, 2000)
    starts = [opt.choose_start("math", 0, 0, 2)[0] for _ in range(50)]
    assert starts.count(1) > 40  # learned to skip L0 for math
    table = client.get("/api/optimizer").json()
    math = next(c for c in table["categories"] if c["category"] == "math")
    assert math["preferred_start"] == 1 and math["levels"][0]["observations"] == 12
    cost, _ = opt.estimate(1)
    assert abs(cost - 0.001) < 1e-6
    opt.reset()


def test_metrics_endpoint(client):
    client.post("/api/route/sync", json={"query": "12 * 12", "source": "test"})
    m = client.get("/api/metrics?source=all").json()
    assert any(s["strategy"] == "adaptive" for s in m["by_strategy"])
    assert 0 <= m["escalation_rate"] <= 1


def test_stream_events(client):
    with client.stream("POST", "/api/route", json={"query": "2^16", "source": "test"}) as r:
        body = "".join(r.iter_text())
    assert "node_start" in body and '"type": "final"' in body
