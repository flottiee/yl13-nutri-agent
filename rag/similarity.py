"""Compare embedding vectors by cosine similarity."""

import math


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if (
        len(a) != len(b)
        or not a
        or not all(type(x) in (int, float) and math.isfinite(x) for x in [*a, *b])
    ):
        raise ValueError("Нужны конечные векторы одной ненулевой размерности")
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
