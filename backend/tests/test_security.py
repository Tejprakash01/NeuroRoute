import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import security
from app.core.engine import RunRequest
from app.security import RateLimiter


def test_rate_limit_per_ip_and_window():
    lim = RateLimiter()
    for i in range(20):
        assert lim.check("1.1.1.1", "/api/route", now=100 + i) is None
    wait = lim.check("1.1.1.1", "/api/route", now=125)
    assert wait is not None and 0 < wait <= 60
    assert lim.check("2.2.2.2", "/api/route", now=125) is None      # other visitors unaffected
    assert lim.check("1.1.1.1", "/api/route", now=170) is None      # window slid past the first hits
    assert lim.check("1.1.1.1", "/api/health", now=170) is None     # unlisted paths never limited


def test_input_caps():
    with pytest.raises(ValidationError):
        RunRequest(query="x" * (security.MAX_QUERY_CHARS + 1))
    with pytest.raises(ValidationError):
        RunRequest(query="hi", force_level=7)
    with pytest.raises(ValidationError):
        RunRequest(query="hi", history=[{"role": "user", "content": "a"}] * (security.MAX_HISTORY + 1))
    assert RunRequest(query="hi").query == "hi"


def _app():
    app = FastAPI()
    app.middleware("http")(security.guard)

    @app.post("/api/route/sync")
    def r():
        return {"ok": True}

    from fastapi import Depends

    @app.post("/api/optimizer/reset", dependencies=[Depends(security.require_admin)])
    def reset():
        return {"ok": True}

    return TestClient(app)


def test_middleware_returns_429_and_413(monkeypatch):
    monkeypatch.setattr(security, "limiter", RateLimiter())
    c = _app()
    h = {"x-forwarded-for": "9.9.9.9, 10.0.0.1"}
    codes = [c.post("/api/route/sync", json={}, headers=h).status_code for _ in range(21)]
    assert codes[:20] == [200] * 20 and codes[20] == 429
    big = c.post("/api/route/sync", content=b"x", headers={"content-length": str(security.MAX_BODY_BYTES + 1),
                                                           "x-forwarded-for": "8.8.8.8"})
    assert big.status_code == 413


def test_admin_token(monkeypatch):
    monkeypatch.setattr(security, "limiter", RateLimiter())
    monkeypatch.setattr(security, "ADMIN_TOKEN", "s3cret")
    c = _app()
    assert c.post("/api/optimizer/reset").status_code == 401
    assert c.post("/api/optimizer/reset", headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert c.post("/api/optimizer/reset", headers={"X-Admin-Token": "s3cret"}).status_code == 200
