"""Local-only candidate selection. Never send unverified chunks to a model."""

import re
from collections import Counter
from math import sqrt

from contracts.models import CandidateEvidence


def terms(text: str) -> set[str]:
    text = re.sub(r"在哪里|哪[个里]|什么|的|由|位于|负责", " ", text)
    words = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text.casefold())
    return {word[i:i+2] for word in words for i in range(max(1, len(word)-1))}


def similarity(left: set[str], right: set[str]) -> float:
    return len(left & right) / sqrt(max(1, len(left) * len(right)))


def reorder(question: str, rows: list[CandidateEvidence], mode: str) -> list[CandidateEvidence]:
    """Keep raw scores intact. Normalize relevance by rank within this call."""
    if mode not in {"mmr", "coverage"}:
        raise ValueError("unknown ranking mode")
    query = terms(question)
    features = [terms(row.chunk.text) for row in rows]
    frequency = Counter(token for tokens in features for token in tokens)
    remaining = list(range(len(rows)))
    order = []
    covered: set[str] = set()
    redundancy = [0.0] * len(rows)
    while remaining:
        missing = query - covered

        def score(i: int) -> float:
            relevance = 1 / sqrt(i + 1)
            if mode == "mmr":
                return 0.55 * relevance - 0.45 * redundancy[i]
            # Reward new question terms and shared non-query terms (possible bridges).
            gain = len(features[i] & missing) / max(1, len(missing))
            shared = (features[i] & covered) - query
            bridge = min(1.0, sum(2 / frequency[t] for t in shared))
            return 0.30 * relevance + 0.40 * gain + 0.20 * bridge - 0.10 * redundancy[i]

        chosen = max(remaining, key=score)
        remaining.remove(chosen)
        order.append(rows[chosen])
        covered.update(features[chosen])
        for i in remaining:
            redundancy[i] = max(redundancy[i], similarity(features[i], features[chosen]))
    return order
