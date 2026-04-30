from __future__ import annotations

import hashlib
import math
from typing import Any


def text_to_vector(text: str, dim: int = 32) -> list[float]:
    hashed = hashlib.sha256(text.encode("utf-8")).digest()
    vector = [((byte / 255.0) * 2.0 - 1.0) for byte in hashed[:dim]]
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class VectorStore:
    def __init__(self) -> None:
        self.vectors: dict[str, list[float]] = {}

    def add(self, entity_id: str, vector: list[float]) -> None:
        self.vectors[entity_id] = vector

    def similarity(self, a: list[float], b: list[float]) -> float:
        return sum(x * y for x, y in zip(a, b))

    def query(self, vector: list[float], top_k: int = 5) -> list[tuple[str, float]]:
        scores = [
            (entity_id, self.similarity(vector, stored))
            for entity_id, stored in self.vectors.items()
        ]
        scores.sort(key=lambda item: item[1], reverse=True)
        return scores[:top_k]

    def get(self, entity_id: str) -> list[float] | None:
        return self.vectors.get(entity_id)

    def all_entities(self) -> list[str]:
        return list(self.vectors)
