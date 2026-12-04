"""Offline stand-ins. No network, no credentials."""

from __future__ import annotations

import hashlib
import re

import numpy as np

DIM = 64


class FakeEmbedder:
    """Deterministic bag-of-words hashing into a unit vector.

    Texts sharing words land near each other, which is enough to test that the permission
    filter, not similarity, decides what comes back.
    """

    def __init__(self, dim: int = DIM):
        self.dim = dim
        self.calls: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._one(t) for t in texts]

    def _one(self, text: str) -> list[float]:
        v = np.zeros(self.dim, dtype="float32")
        for word in re.findall(r"[a-z0-9]+", text.lower()):
            h = int(hashlib.md5(word.encode()).hexdigest(), 16)
            v[h % self.dim] += 1.0
        n = np.linalg.norm(v)
        return (v / n if n else v).tolist()
