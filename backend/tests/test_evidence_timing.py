import asyncio
import time

from app.tools import web


def _fake(delay: float, hits: int, tag: str):
    async def fn(query: str, k: int = 4):
        await asyncio.sleep(delay)
        return [{"source": f"{tag}{i}", "title": tag, "text": f"{tag} passage {i}"} for i in range(hits)]
    return fn


def _run(monkeypatch, ddg, wiki, **kw):
    monkeypatch.setattr(web, "web_search", ddg)
    monkeypatch.setattr(web, "wikipedia", wiki)
    t0 = time.perf_counter()
    out = asyncio.run(web.gather_evidence("q", **kw))
    return out, time.perf_counter() - t0


def test_slow_web_is_dropped_after_soft_deadline(monkeypatch):
    out, took = _run(monkeypatch, _fake(1.0, 2, "ddg"), _fake(0.05, 2, "wiki"), soft_s=0.3, hard_s=2.0)
    assert 0.25 < took < 0.6
    assert [p["source"] for p in out] == ["wiki0", "wiki1"]


def test_both_sources_used_when_fast(monkeypatch):
    out, took = _run(monkeypatch, _fake(0.1, 2, "ddg"), _fake(0.05, 2, "wiki"), soft_s=0.5, hard_s=2.0)
    assert took < 0.3                      # doesn't wait for the soft deadline once both are in
    assert len(out) == 4


def test_waits_past_soft_deadline_when_nothing_arrived(monkeypatch):
    out, took = _run(monkeypatch, _fake(0.6, 2, "ddg"), _fake(0.05, 0, "wiki"), soft_s=0.2, hard_s=2.0)
    assert 0.55 < took < 0.9               # empty Wikipedia result doesn't count; waits for DuckDuckGo
    assert [p["source"] for p in out] == ["ddg0", "ddg1"]


def test_hard_deadline(monkeypatch):
    out, took = _run(monkeypatch, _fake(5, 2, "ddg"), _fake(5, 2, "wiki"), soft_s=0.1, hard_s=0.4)
    assert took < 0.6 and out == []
