"""Protection for the public deployment: per-IP rate limits, request size caps, admin token, CORS origins.

Everything runs on free API quotas, so one visitor (or bot) sending requests in a loop could use up the
daily limits for everyone. Limits are in memory per process, which is enough for a single instance.
"""
from __future__ import annotations

import hmac
import os
import time
from collections import defaultdict, deque

from fastapi import Header, HTTPException, Request
from fastapi.responses import JSONResponse

# (requests, window seconds) per client IP, by path prefix; the first matching prefix wins
LIMITS: list[tuple[str, list[tuple[int, int]]]] = [
    ("/api/route", [(int(os.getenv("RATE_PER_MIN", "20")), 60), (int(os.getenv("RATE_PER_DAY", "300")), 86400)]),
    ("/api/estimate", [(120, 60)]),  # classifier only, no LLM; called while typing
    ("/api/optimizer/reset", [(5, 60)]),
]
MAX_BODY_BYTES = 12 * 1024 * 1024
MAX_QUERY_CHARS = 4000
MAX_IMAGE_CHARS = 4 * 1024 * 1024   # data URL, about 3 MB of image (the UI downsizes to 1024 px)
MAX_AUDIO_CHARS = 8 * 1024 * 1024   # data URL, about 6 MB of audio
MAX_HISTORY = 6

ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")


def cors_origins() -> list[str]:
    """Same-origin in production (the API serves the frontend), so only explicit extras and local dev."""
    extra = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "").split(",") if o.strip()]
    return extra + ["http://localhost:5173", "http://127.0.0.1:5173"]


def client_ip(request: Request) -> str:
    # Render (and most proxies) put the real client first in X-Forwarded-For
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(self):
        self.hits: dict[tuple[str, str, int], deque] = defaultdict(deque)

    def check(self, key: str, path: str, now: float | None = None) -> int | None:
        """Record a hit; return seconds to wait if over a limit, else None."""
        now = time.monotonic() if now is None else now
        for prefix, rules in LIMITS:
            if not path.startswith(prefix):
                continue
            for limit, window in rules:
                q = self.hits[(key, prefix, window)]
                while q and q[0] <= now - window:
                    q.popleft()
                if len(q) >= limit:
                    return int(q[0] + window - now) + 1
            for _, window in rules:
                self.hits[(key, prefix, window)].append(now)
            return None
        return None

    def prune(self, now: float | None = None):
        now = time.monotonic() if now is None else now
        for k in [k for k, q in self.hits.items() if not q or q[-1] <= now - k[2]]:
            del self.hits[k]


limiter = RateLimiter()
_last_prune = [time.monotonic()]


async def guard(request: Request, call_next):
    """Middleware: body size cap + per-IP rate limit on the API."""
    path = request.url.path
    if path.startswith("/api/") and request.method == "POST":
        size = request.headers.get("content-length")
        if size and size.isdigit() and int(size) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "Request too large (max 12 MB)."}, status_code=413)
        wait = limiter.check(client_ip(request), path)
        if wait is not None:
            return JSONResponse(
                {"detail": f"Too many requests. This demo runs on free API quotas; please wait {wait} s."},
                status_code=429, headers={"Retry-After": str(wait)})
        if time.monotonic() - _last_prune[0] > 600:
            _last_prune[0] = time.monotonic()
            limiter.prune()
    return await call_next(request)


def require_admin(x_admin_token: str = Header(default="")):
    """If ADMIN_TOKEN is set (it is on Render), state-changing admin endpoints need it."""
    if ADMIN_TOKEN and not hmac.compare_digest(x_admin_token, ADMIN_TOKEN):
        raise HTTPException(401, "Admin token required.")
