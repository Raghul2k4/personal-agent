"""Pluggable embedding interface and an offline deterministic implementation.

A real embedding model can replace `HashEmbedder` by implementing the same
`embed(text) -> list[float]` method. Nothing else in the memory layer changes.
"""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

DIMENSIONS = 128


class Embedder(Protocol):
    def embed(self, text: str) -> list[float]: ...


class HashEmbedder:
    """Offline bag-of-words hashing embedder. No network, no API key.

    It captures lexical similarity well enough for local preference recall and
    is intentionally replaceable with a learned embedding model later.
    """

    def __init__(self, dimensions: int = DIMENSIONS) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for token in re.findall(r"\w+", text.lower()):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(digest, "big") % self.dimensions] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


def cosine(left: list[float], right: list[float]) -> float:
    """Cosine similarity for normalized vectors."""
    if len(left) != len(right):
        return 0.0
    return sum(a * b for a, b in zip(left, right, strict=False))
