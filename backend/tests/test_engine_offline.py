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


def test_stream_events(client):
    with client.stream("POST", "/api/route", json={"query": "2^16", "source": "test"}) as r:
        body = "".join(r.iter_text())
    assert "node_start" in body and '"type": "final"' in body
