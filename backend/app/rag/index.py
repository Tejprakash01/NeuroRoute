"""Hybrid retrieval over the private knowledge base: BM25 + dense embeddings with
reciprocal-rank fusion. Dense embeddings are optional (Gemini API); BM25 always works."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from rank_bm25 import BM25Okapi

from app.config import DATA_DIR, KB_DIR

log = logging.getLogger("neuroroute.rag")

STOP = set(
    """a an the and or of to in on for is are was were be been with by at as it its this that these those
    what which who whom how why when where do does did can could should would will shall may might must i
    me my we our you your he she they them their there here from about into over under than then so if
    not no yes any all each per up out off just also very much many more most some such only own same
    too s t get got have has had am please tell explain give""".split()
)

TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOP]


@dataclass
class Chunk:
    id: int
    doc: str
    title: str
    section: str
    text: str

    def cite(self) -> str:
        return f"{self.title} â€” {self.section}"


class KBIndex:
    def __init__(self, kb_dir: Path = KB_DIR):
        self.chunks: list[Chunk] = []
        for path in sorted(kb_dir.glob("*.md")):
            self._load(path)
        self.tokens = [tokenize(c.section + " " + c.text) for c in self.chunks]
        self.bm25 = BM25Okapi(self.tokens)
        self.vocab = {t for toks in self.tokens for t in toks}
        # Distinctive names / product codes: a strong signal that a query is about the private KB
        self.signature = {"aerolark", "skylark", "x2", "nestbox", "flightdeck", "ledgerline", "peoplehub",
                          "vaultkey", "care+", "rma", "e14", "e22", "e31", "e40", "okonkwo", "ranganathan",
                          "varga", "lindqvist", "chandrasekar", "halden", "port calder", "secops"}
        self.emb: np.ndarray | None = None
        self.emb_status = "pending"

    def _load(self, path: Path) -> None:
        raw = path.read_text(encoding="utf-8")
        title_m = re.search(r"^# (.+)$", raw, re.M)
        title = title_m.group(1).strip() if title_m else path.stem
        parts = re.split(r"^## ", raw, flags=re.M)
        for part in parts[1:]:
            section, _, body = part.partition("\n")
            body = body.strip()
            words = body.split()
            # split long sections into ~180-word windows with overlap
            step, size = 150, 180
            if len(words) <= size:
                windows = [body]
            else:
                windows = [" ".join(words[i : i + size]) for i in range(0, len(words), step)]
            for w in windows:
                self.chunks.append(Chunk(len(self.chunks), path.stem, title, section.strip(), w))

    # ----------------------------------------------------------- embeddings
    async def build_embeddings(self, hub) -> None:
        texts = [f"{c.title}. {c.section}. {c.text}" for c in self.chunks]
        digest = hashlib.sha1(("|".join(texts) + hub.embedding["id"]).encode()).hexdigest()[:16]
        cache = DATA_DIR / f"kb_emb_{digest}.npy"
        if cache.exists():
            self.emb = np.load(cache)
            self.emb_status = "ready (cached)"
            return
        try:
            self.emb, _ = await hub.embed(texts)
            np.save(cache, self.emb)
            self.emb_status = "ready"
        except Exception as e:  # dense retrieval is optional
            self.emb_status = f"unavailable: {str(e)[:120]}"
            log.warning("KB embeddings unavailable, using BM25 only: %s", e)

    # ----------------------------------------------------------- scoring
    def kb_relevance(self, query: str) -> float:
        q = query.lower()
        qtok = tokenize(query)
        if not qtok:
            return 0.0
        if any(s in qtok or (len(s) > 4 and s in q) for s in self.signature):
            return 1.0
        scores = self.bm25.get_scores(qtok)
        best = float(scores.max()) if len(scores) else 0.0
        # normalise by query length so long queries don't automatically look relevant
        norm = best / (1.0 + 1.6 * math.sqrt(len(qtok)))
        return float(1 / (1 + math.exp(-(norm - 2.2) * 1.6)))

    async def search(self, query: str, hub=None, k: int = 3) -> tuple[list[dict], float]:
        qtok = tokenize(query)
        bm = self.bm25.get_scores(qtok) if qtok else np.zeros(len(self.chunks))
        bm_rank = np.argsort(-bm)
        fused = {int(i): 1 / (60 + r) for r, i in enumerate(bm_rank[:20])}
        cost = 0.0
        if self.emb is not None and hub is not None:
            try:
                qv, cost = await hub.embed([query])
                sims = self.emb @ qv[0]
                for r, i in enumerate(np.argsort(-sims)[:20]):
                    fused[int(i)] = fused.get(int(i), 0) + 1 / (60 + r)
            except Exception as e:
                log.warning("query embedding failed: %s", e)
        top = sorted(fused.items(), key=lambda x: -x[1])[:k]
        out = []
        for i, s in top:
            c = self.chunks[i]
            out.append({"id": c.id, "source": c.cite(), "text": c.text, "score": round(s, 4),
                        "bm25": round(float(bm[i]), 2)})
        return out, cost

    def stats(self) -> dict:
        return {"chunks": len(self.chunks), "docs": len({c.doc for c in self.chunks}),
                "embeddings": self.emb_status}


def format_context(passages: list[dict]) -> str:
    return "\n\n".join(f"[{i+1}] ({p['source']})\n{p['text']}" for i, p in enumerate(passages))


if __name__ == "__main__":
    idx = KBIndex()
    print(json.dumps(idx.stats()), sorted(idx.signature))
    for q in ["How many vacation days do I get?", "What does error E22 mean?", "capital of France",
              "What is the hotel cap in Tokyo?", "how do vaccines work", "what is the meal allowance abroad"]:
        print(round(idx.kb_relevance(q), 3), q)
