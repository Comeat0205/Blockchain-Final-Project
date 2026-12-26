"""Local-only candidate selection. Never send unverified chunks to a model."""

import re
from collections import Counter
from math import sqrt
from itertools import combinations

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
    # Match literal names across passages, discount generic suffixes like 学院.
    names = [set(re.findall(r"[\w]{1,18}?(?:基金会|学院|公司|中心|研究所|大学|部门|小组)",
                            re.sub(r"由|隶属|归属|来自|设立方是|负责方是"," ",row.chunk.text)))
             for row in rows]
    linked = set()
    remaining = list(range(len(rows)))
    order = []
    covered: set[str] = set()
    redundancy = [0.0] * len(rows)
    def add(chosen: int) -> None:
        remaining.remove(chosen)
        order.append(rows[chosen])
        covered.update(features[chosen])
        linked.update(names[chosen])
        for k in remaining:
            redundancy[k] = max(redundancy[k], similarity(features[k], features[chosen]))

    # Seed a complementary pair jointly. A greedy first pick may lock onto
    # a highly ranked office belonging to the wrong organization.
    if mode == "coverage" and query:
        pairs = []
        for i, j in combinations(remaining, 2):
            if not names[i] & names[j]:
                continue
            left, right = features[i] & query, features[j] & query
            if not (left - right and right - left):
                continue
            coverage = len(left | right) / len(query)
            rank = (1 / sqrt(i+1) + 1 / sqrt(j+1)) / 2
            value = 0.4 * coverage + 0.3 * rank - 0.1 * similarity(features[i], features[j])
            pairs.append((value, i, j))
        if pairs:
            _, i, j = max(pairs, key=lambda pair: pair[0])
            add(i)
            add(j)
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
            if linked and names[i]:
                bridge = float(bool(linked & names[i]))
            return 0.30 * relevance + 0.40 * gain + 0.20 * bridge - 0.10 * redundancy[i]

        add(max(remaining, key=score))
    return order
