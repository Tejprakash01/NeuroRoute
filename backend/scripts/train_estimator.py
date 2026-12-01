"""Train the complexity estimator (softmax regression, pure numpy) and export weights as JSON.

Usage:  python -m scripts.train_estimator
Evaluation holds out whole seed prompts (not just augmented variants) for an honest accuracy figure.
"""
from __future__ import annotations

import json
import random
from collections import Counter

import numpy as np

from app.config import ESTIMATOR_WEIGHTS
from app.core.features import CATEGORIES, DENSE_NAMES, dense, ngrams
from app.rag.index import KBIndex
from scripts.estimator_data import PREFIXES, SEEDS, SUFFIXES

random.seed(7)
np.random.seed(7)


def augment(seed: str, n: int = 6) -> list[str]:
    out = {seed}
    for _ in range(n * 3):
        if len(out) >= n:
            break
        s = random.choice(PREFIXES)
        body = seed[0].lower() + seed[1:] if s else seed
        v = s + body + random.choice(SUFFIXES)
        if random.random() < 0.25:
            v = v.lower()
        if random.random() < 0.2:
            v = v.rstrip("?")
        out.add(v)
    return list(out)


def build(samples, kb, vocab=None):
    if vocab is None:
        cnt = Counter(g for text, _ in samples for g in set(ngrams(text)))
        vocab = {g: i for i, g in enumerate(sorted(g for g, c in cnt.items() if c >= 2))}
    V = len(vocab)
    X = np.zeros((len(samples), V + len(DENSE_NAMES)), dtype=np.float32)
    y = np.zeros(len(samples), dtype=np.int64)
    for r, (text, label) in enumerate(samples):
        for g in ngrams(text):
            j = vocab.get(g)
            if j is not None:
                X[r, j] = 1.0
        d = dense(text, kb.kb_relevance(text))
        X[r, V:] = [d[n] for n in DENSE_NAMES]
        y[r] = CATEGORIES.index(label)
    return X, y, vocab


def train(X, y, C=len(CATEGORIES), epochs=600, lr=0.5, l2=1e-3):
    n, f = X.shape
    W = np.zeros((C, f), dtype=np.float32)
    b = np.zeros(C, dtype=np.float32)
    Y = np.eye(C, dtype=np.float32)[y]
    # class weights to balance categories
    cw = (n / (C * np.bincount(y, minlength=C).clip(1))).astype(np.float32)
    sw = cw[y][:, None]
    for _ in range(epochs):
        Z = X @ W.T + b
        Z -= Z.max(1, keepdims=True)
        P = np.exp(Z)
        P /= P.sum(1, keepdims=True)
        G = (P - Y) * sw / n
        W -= lr * (G.T @ X + l2 * W)
        b -= lr * G.sum(0)
    return W, b


def predict(W, b, X):
    return (X @ W.T + b).argmax(1)


def main():
    kb = KBIndex()
    seeds = [(s, c) for c, lst in SEEDS.items() for s in lst]
    random.shuffle(seeds)
    split = int(len(seeds) * 0.8)
    tr_seeds, te_seeds = seeds[:split], seeds[split:]
    tr = [(v, c) for s, c in tr_seeds for v in augment(s)]
    te = [(s, c) for s, c in te_seeds]
    Xtr, ytr, vocab = build(tr, kb)
    Xte, yte, _ = build(te, kb, vocab)
    W, b = train(Xtr, ytr)
    acc = float((predict(W, b, Xte) == yte).mean())
    print(f"held-out seed accuracy: {acc:.3f}  (train={len(tr)}, test seeds={len(te)})")
    for i, c in enumerate(CATEGORIES):
        m = yte == i
        if m.any():
            print(f"  {c:10s} {float((predict(W, b, Xte[m]) == i).mean()):.2f}  n={int(m.sum())}")

    # final model on everything
    allv = [(v, c) for s, c in seeds for v in augment(s)]
    X, y, vocab = build(allv, kb)
    W, b = train(X, y)
    ESTIMATOR_WEIGHTS.write_text(json.dumps({
        "vocab": vocab, "W": np.round(W, 5).tolist(), "b": np.round(b, 5).tolist(),
        "meta": {"categories": CATEGORIES, "dense": DENSE_NAMES, "heldout_accuracy": round(acc, 3),
                 "train_samples": len(allv), "seeds": len(seeds)},
    }), encoding="utf-8")
    print(f"saved {ESTIMATOR_WEIGHTS} (vocab={len(vocab)}, samples={len(allv)})")


if __name__ == "__main__":
    main()
