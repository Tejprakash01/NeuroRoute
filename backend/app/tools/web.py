"""Free web evidence: DuckDuckGo search (ddgs) + Wikipedia REST API."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

import httpx

log = logging.getLogger("neuroroute.web")
UA = {"User-Agent": "NeuroRoute/1.0 (educational research demo)"}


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
            hits = r.json().get("query", {}).get("search", [])
            out = []
            for h in hits:
                title = h["title"]
                s = await c.get("https://en.wikipedia.org/api/rest_v1/page/summary/" + title.replace(" ", "_"))
                if s.status_code == 200:
                    j = s.json()
                    out.append({"source": f"Wikipedia: {title}", "title": title, "text": j.get("extract", "")})
            return out
    except Exception as e:
        log.warning("wikipedia failed: %s", e)
        return []


async def gather_evidence(query: str) -> list[dict]:
    web, wiki = await asyncio.gather(web_search(query), wikipedia(query))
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
