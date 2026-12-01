"""Unified access to Groq, Gemini and OpenRouter through their OpenAI-compatible APIs.

Features: role-based fallback chains, per-provider rate limiting, rate-limit cooldowns,
token accounting and shadow-cost computation.
"""
from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import httpx
import numpy as np
import yaml

from app.config import INTERACTIVE_PATIENCE, MODELS_YAML

log = logging.getLogger("neuroroute.hub")


class ProviderError(Exception):
    pass


class RateLimited(ProviderError):
    def __init__(self, msg: str, retry_after: float):
        super().__init__(msg)
        self.retry_after = retry_after


@dataclass
class ModelSpec:
    key: str
    provider: str
    id: str
    label: str
    price_in: float
    price_out: float
    extra: dict = field(default_factory=dict)
    min_max_tokens: int = 0
    vision: bool = False
    tools: bool = False

    def cost(self, tin: int, tout: int) -> float:
        return (tin * self.price_in + tout * self.price_out) / 1_000_000


@dataclass
class LLMResult:
    text: str
    model_key: str
    model_label: str
    provider: str
    input_tokens: int
    output_tokens: int
    cost: float
    latency_ms: float
    tool_calls: list | None = None
    raw_message: dict | None = None
    fallbacks: list[str] = field(default_factory=list)


class RateLimiter:
    """Sliding-window requests-per-minute limiter."""

    def __init__(self, rpm: int):
        self.rpm = rpm
        self.calls: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def acquire(self, max_wait: float) -> float:
        """Wait for a free slot; returns the seconds spent waiting."""
        start = time.monotonic()
        deadline = start + max_wait
        while True:
            async with self.lock:
                now = time.monotonic()
                while self.calls and now - self.calls[0] > 60:
                    self.calls.popleft()
                if len(self.calls) < self.rpm:
                    self.calls.append(now)
                    return now - start
                wait = 60 - (now - self.calls[0]) + 0.05
            if time.monotonic() + wait > deadline:
                raise RateLimited("local rpm budget exhausted", wait)
            await asyncio.sleep(wait)


class ModelHub:
    def __init__(self, path=MODELS_YAML):
        cfg = yaml.safe_load(open(path, encoding="utf-8"))
        self.providers: dict[str, dict] = cfg["providers"]
        self.models: dict[str, ModelSpec] = {}
        for key, m in cfg["models"].items():
            self.models[key] = ModelSpec(
                key=key,
                provider=m["provider"],
                id=m["id"],
                label=m.get("label", m["id"]),
                price_in=m["price"][0],
                price_out=m["price"][1],
                extra=m.get("extra", {}) or {},
                min_max_tokens=m.get("min_max_tokens", 0),
                vision=m.get("vision", False),
                tools=m.get("tools", False),
            )
        roles = dict(cfg["roles"])
        # roles to borrow from when every model of a role is unavailable (e.g. retired free models)
        self.fallback_roles: list[str] = roles.pop("fallback", [])
        self.roles: dict[str, list[str]] = roles
        self.embedding = cfg["embedding"]
        self.asr = cfg["asr"]
        # Groq and Gemini rate-limit each model separately; OpenRouter's free tier limits the whole key.
        self.limiters = {p: RateLimiter(v.get("rpm", 20)) for p, v in self.providers.items()}
        self.model_limiters = {k: RateLimiter(self.providers[m.provider].get("rpm", 20)) for k, m in self.models.items()
                               if self.providers[m.provider].get("per_model")}
        self.wait_s = 0.0  # total time spent queueing for rate limits (benchmarks report latency without it)
        self.cooldown: dict[str, float] = {}
        self.disabled: dict[str, str] = {}  # model key -> reason (e.g. 404 model not found)
        self.patience = INTERACTIVE_PATIENCE
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0))

    # ------------------------------------------------------------------ helpers
    def key_for(self, provider: str) -> str | None:
        return os.getenv(self.providers[provider]["key_env"]) or None

    def provider_status(self) -> dict[str, bool]:
        return {p: bool(self.key_for(p)) for p in self.providers}

    def available(self, spec: ModelSpec) -> bool:
        if spec.key in self.disabled or not self.key_for(spec.provider):
            return False
        return self.cooldown.get(spec.key, 0) <= time.monotonic()

    def _candidates(self, role: str) -> list[str]:
        """The role's own chain, then models borrowed from the fallback roles (deduplicated)."""
        out = list(self.roles[role])
        for r in self.fallback_roles:
            out += [k for k in self.roles.get(r, []) if k not in out]
        return out

    def primary(self, role: str, exclude: set[str] | None = None) -> ModelSpec | None:
        for k in self._candidates(role) if role in self.roles else []:
            spec = self.models[k]
            if self.available(spec) and not (exclude and k in exclude):
                return spec
        return None

    def role_table(self) -> dict[str, list[dict]]:
        out = {}
        for role, keys in self.roles.items():
            out[role] = [
                {
                    "key": k,
                    "label": self.models[k].label,
                    "provider": self.models[k].provider,
                    "price": [self.models[k].price_in, self.models[k].price_out],
                    "available": self.available(self.models[k]),
                    "disabled": self.disabled.get(k),
                }
                for k in keys
            ]
        return out

    def _limiter(self, spec: ModelSpec) -> RateLimiter:
        return self.model_limiters.get(spec.key) or self.limiters[spec.provider]

    def _headers(self, provider: str) -> dict:
        h = {"Authorization": f"Bearer {self.key_for(provider)}"}
        if provider == "openrouter":
            h["HTTP-Referer"] = "https://github.com/neuroroute"
            h["X-Title"] = "NeuroRoute"
        return h

    # ------------------------------------------------------------------ chat
    async def chat(
        self,
        role: str,
        messages: list[dict],
        *,
        temperature: float = 0.3,
        max_tokens: int = 800,
        tools: list[dict] | None = None,
        needs_vision: bool = False,
        exclude: set[str] | None = None,
    ) -> LLMResult:
        errors: list[str] = []
        candidates = self._candidates(role)
        preferred = [k for k in candidates if not exclude or k not in exclude]
        if any(self.available(self.models[k]) for k in preferred):
            candidates = preferred  # otherwise: better a duplicate model than no answer
        for key in candidates:
            spec = self.models[key]
            if needs_vision and not spec.vision:
                continue
            if not self.available(spec):
                why = self.disabled.get(key)
                errors.append(f"{spec.label}: {'unavailable (' + why[:60] + ')' if why else 'cooling down'}")
                continue
            use_tools = tools if (tools and spec.tools) else None
            try:
                res = await self._call(spec, messages, temperature, max_tokens, use_tools)
                res.fallbacks = errors
                if errors:
                    log.info("role %s served by %s after: %s", role, spec.label, "; ".join(errors))
                return res
            except RateLimited as e:
                self.cooldown[key] = time.monotonic() + min(e.retry_after, 120)
                errors.append(f"{spec.label}: rate limited")
            except ProviderError as e:
                msg = str(e)
                if _is_gone(msg):
                    self.disabled[key] = msg[:300]
                    log.warning("disabling %s: %s", spec.label, msg[:300])
                errors.append(f"{spec.label}: {msg[:160]}")
            except (httpx.HTTPError, asyncio.TimeoutError) as e:
                errors.append(f"{spec.label}: {type(e).__name__}")
        raise ProviderError(f"No model succeeded for role '{role}'. " + " | ".join(errors))

    async def _call(self, spec, messages, temperature, max_tokens, tools) -> LLMResult:
        prov = self.providers[spec.provider]
        payload: dict[str, Any] = {
            "model": spec.id,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max(max_tokens, spec.min_max_tokens),
            **spec.extra,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"
        for attempt in range(3):
            self.wait_s += await self._limiter(spec).acquire(self.patience)
            t0 = time.perf_counter()
            r = await self.client.post(
                f"{prov['base_url']}/chat/completions", json=payload, headers=self._headers(spec.provider)
            )
            latency = (time.perf_counter() - t0) * 1000
            if r.status_code == 429:
                ra = _retry_after(r)
                if ra <= self.patience and attempt < 2:
                    await asyncio.sleep(ra)
                    self.wait_s += ra
                    continue
                raise RateLimited(f"429 from {spec.provider}", ra)
            if r.status_code >= 500 and attempt < 1:
                await asyncio.sleep(0.5)
                continue
            if r.status_code >= 400:
                raise ProviderError(f"{r.status_code} {r.text[:300]}")
            data = r.json()
            if "error" in data and not data.get("choices"):
                err = data["error"]
                code = err.get("code") if isinstance(err, dict) else None
                if code == 429:
                    raise RateLimited(f"429 from {spec.provider}", 30)
                raise ProviderError(f"{code} {str(err)[:300]}")
            msg = data["choices"][0]["message"]
            content = msg.get("content") or ""
            if isinstance(content, list):
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            content = _strip_think(content)
            usage = data.get("usage") or {}
            tin = int(usage.get("prompt_tokens") or _approx_tokens(messages))
            tout = int(usage.get("completion_tokens") or max(1, len(content) // 4))
            tool_calls = msg.get("tool_calls") or None
            raw = None
            if tool_calls:
                raw = {"role": "assistant", "content": content or None, "tool_calls": tool_calls}
            elif not content.strip():
                raise ProviderError("empty completion")
            return LLMResult(
                text=content.strip(),
                model_key=spec.key,
                model_label=spec.label,
                provider=spec.provider,
                input_tokens=tin,
                output_tokens=tout,
                cost=spec.cost(tin, tout),
                latency_ms=latency,
                tool_calls=tool_calls,
                raw_message=raw,
            )
        raise ProviderError("exhausted retries")

    # ------------------------------------------------------------------ embeddings
    async def embed(self, texts: list[str]) -> tuple[np.ndarray, float]:
        cfg = self.embedding
        prov = cfg["provider"]
        if not self.key_for(prov):
            raise ProviderError("no embedding key")
        vecs: list[list[float]] = []
        tokens = 0
        for i in range(0, len(texts), 90):
            batch = texts[i : i + 90]
            payload = {"model": cfg["id"], "input": batch}
            if cfg.get("dimensions"):
                payload["dimensions"] = cfg["dimensions"]
            self.wait_s += await self.limiters[prov].acquire(max(self.patience, 30))
            r = await self.client.post(
                f"{self.providers[prov]['base_url']}/embeddings", json=payload, headers=self._headers(prov)
            )
            if r.status_code >= 400:
                raise ProviderError(f"embed {r.status_code} {r.text[:200]}")
            data = r.json()
            items = data["data"]
            if all("index" in d for d in items):  # Gemini's OpenAI-compatible endpoint omits "index"
                items = sorted(items, key=lambda d: d["index"])
            vecs.extend(d["embedding"] for d in items)
            tokens += sum(len(t) // 4 for t in batch)
        arr = np.asarray(vecs, dtype=np.float32)
        arr /= np.linalg.norm(arr, axis=1, keepdims=True) + 1e-9
        return arr, tokens * cfg["price"] / 1_000_000

    # ------------------------------------------------------------------ speech
    async def transcribe(self, audio: bytes, mime: str = "audio/webm") -> LLMResult:
        cfg = self.asr
        prov = cfg["provider"]
        if not self.key_for(prov):
            raise ProviderError("no ASR key")
        ext = {"audio/webm": "webm", "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3",
               "audio/mp4": "m4a", "audio/ogg": "ogg"}.get(mime.split(";")[0], "webm")
        await self.limiters[prov].acquire(self.patience)
        t0 = time.perf_counter()
        r = await self.client.post(
            f"{self.providers[prov]['base_url']}/audio/transcriptions",
            headers=self._headers(prov),
            data={"model": cfg["id"], "response_format": "verbose_json"},
            files={"file": (f"audio.{ext}", audio, mime.split(";")[0])},
        )
        latency = (time.perf_counter() - t0) * 1000
        if r.status_code >= 400:
            raise ProviderError(f"asr {r.status_code} {r.text[:200]}")
        data = r.json()
        dur = float(data.get("duration") or 10)
        return LLMResult(
            text=(data.get("text") or "").strip(),
            model_key="whisper",
            model_label="Whisper v3 Turbo",
            provider=prov,
            input_tokens=0,
            output_tokens=0,
            cost=max(dur, 10) / 3600 * cfg["price_per_hour"],
            latency_ms=latency,
        )


def _retry_after(r: httpx.Response) -> float:
    try:
        return float(r.headers.get("retry-after", "20"))
    except ValueError:
        return 20.0


def _approx_tokens(messages: list[dict]) -> int:
    n = 0
    for m in messages:
        c = m.get("content")
        if isinstance(c, str):
            n += len(c) // 4
        elif isinstance(c, list):
            for p in c:
                n += len(p.get("text", "")) // 4 if p.get("type") == "text" else 800
    return max(n, 1)


_THINK = re.compile(r"<think>.*?</think>", re.S)
_UNCLOSED_THINK = re.compile(r"^\s*<think>.*", re.S)
# GPT-OSS sometimes leaks its internal browsing citations, e.g. "【1†L1-L3】"
_OSS_CITATION = re.compile(r"【[^】]{0,40}】")


def _is_gone(msg: str) -> bool:
    """Errors meaning the model will never work for this key (retired, renamed, closed to new users)."""
    m = msg.lower()
    return (msg.startswith("404") or "model_not_found" in m or "decommissioned" in m
            or "no longer available" in m or "does not exist" in m or "is not a valid model" in m
            or "no endpoints found" in m and "data policy" not in m)


def _strip_think(text: str) -> str:
    # Some open models emit <think>...</think> blocks (occasionally unclosed when truncated)
    if "<think>" in text:
        text = _THINK.sub("", text)
        text = _UNCLOSED_THINK.sub("", text)
    return _OSS_CITATION.sub("", text)


def decode_data_url(data_url: str) -> tuple[bytes, str]:
    if data_url.startswith("data:"):
        header, b64 = data_url.split(",", 1)
        mime = header[5:].split(";")[0]
        return base64.b64decode(b64), mime
    return base64.b64decode(data_url), "application/octet-stream"
