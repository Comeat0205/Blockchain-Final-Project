"""Rank within the single read-only index selected by the backend."""

from math import isfinite

from contracts.models import CandidateEvidence, SharedIndex


def rank_candidates(question: str, index: SharedIndex, limit: int) -> list[CandidateEvidence]:
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer from 1 to 100")
    if not question.strip():
        raise ValueError("question is blank")

    versions = {v.key for v in index.manifest.versions}
    if not versions:
        return []
    if len({key.doc_id for key in versions}) != len(versions):
        raise ValueError("multiple active versions in one index")

    best: dict[str, CandidateEvidence] = {}
    for row in index.rank(question, limit=limit):
        ref = row.chunk.ref
        if ref.key not in versions:
            raise ValueError("rank returned a chunk outside the selected index")
        if type(row.score) not in (int, float) or not isfinite(row.score):
            raise ValueError("invalid retrieval score")
        previous = best.get(ref.chunk_id)
        if previous and previous.chunk != row.chunk:
            raise ValueError("conflicting chunks with the same ID")
        if previous is None or row.score > previous.score:
            best[ref.chunk_id] = CandidateEvidence(row.chunk, float(row.score))

    return sorted(best.values(), key=lambda item: (-item.score, item.chunk.ref.chunk_id))[:limit]
