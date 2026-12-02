"""Free web evidence: DuckDuckGo search (ddgs) + Wikipedia REST API."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import httpx

log = logging.getLogger("neuroroute.web")
UA = {"User-Agent": "NeuroRoute/1.0 (https://github.com/Tejprakash01/NeuroRoute)"}


def _ddg(query: str, k: int) -> list[dict]:
    from ddgs import DDGS

    with DDGS() as d:
        rows = d.text(query, max_results=k) or []
    return [{"source": r.get("href", ""), "title": r.get("title", ""), "text": r.get("body", "")} for r in rows]


async def web_search(query: str, k: int = 4) -> list[dict]:
    try:
        return await asyncio.wait_for(asyncio.to_thread(_ddg, query, k), timeout=8)
    except Exception as e:
        log.warning("web search failed: %s", e)
        return []


async def wikipedia(query: str, k: int = 2) -> list[dict]:
    try:
        async with httpx.AsyncClient(timeout=6, headers=UA) as c:
            r = await c.get("https://en.wikipedia.org/w/api.php", params={
                "action": "query", "list": "search", "srsearch": query, "srlimit": k, "format": "json"})
            titles = [h["title"] for h in r.json().get("query", {}).get("search", [])]
            pages = await asyncio.gather(*[
                c.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + t.replace(" ", "_")) for t in titles],
                return_exceptions=True)
            return [{"source": f"Wikipedia: {t}", "title": t, "text": s.json().get("extract", "")}
                    for t, s in zip(titles, pages) if not isinstance(s, Exception) and s.status_code == 200]
    except Exception as e:
        log.warning("wikipedia failed: %s", e)
        return []


async def gather_evidence(query: str, soft_s: float = 2.5, hard_s: float = 5.0) -> list[dict]:
    """Web + Wikipedia in parallel. After `soft_s`, use whatever has arrived (Wikipedia typically answers in
    1-1.7 s, DuckDuckGo in 2-4 s); only if nothing useful has arrived yet, keep waiting up to `hard_s`."""
    tasks = [asyncio.create_task(web_search(query)), asyncio.create_task(wikipedia(query))]
    loop = asyncio.get_running_loop()
    start = loop.time()
    pending = set(tasks)
    while pending:
        elapsed = loop.time() - start
        have = any(t.done() and t.result() for t in tasks)
        if elapsed >= hard_s or (have and elapsed >= soft_s):
            break
        timeout = (soft_s if have or elapsed < soft_s else hard_s) - elapsed
        _, pending = await asyncio.wait(pending, timeout=max(timeout, 0), return_when=asyncio.FIRST_COMPLETED)
    web, wiki = [t.result() if t.done() else [] for t in tasks]
    for t in tasks:
        t.cancel()
    seen, out = set(), []
    for p in wiki + web:
        key = p["text"][:80]
        if p["text"] and key not in seen:
            seen.add(key)
            out.append({"source": p["source"] or p["title"], "text": p["text"][:700]})
    return out[:4]


def now_info(_: dict | None = None) -> str:
    n = datetime.now(timezone.utc)
    return f"Current UTC date/time: {n:%A, %d %B %Y, %H:%M} UTC"


DATETIME_SCHEMA = {
    "type": "function",
    "function": {
        "name": "current_datetime",
        "description": "Get the current date, weekday and time (UTC).",
        "parameters": {"type": "object", "properties": {}},
    },
}
