"""C's two independent entry points. The backend verifies evidence between calls."""

from typing import Sequence

from contracts.models import (
    AnswerDraft, CandidateEvidence, HippoRagConfig, SharedIndex, VerifiedEvidence,
)

from . import client, generation
from .ranking import rank_candidates


def retrieve_evidence(
    question: str, index: SharedIndex, *, limit: int
) -> Sequence[CandidateEvidence]:
    return rank_candidates(question, index, limit)


def generate_answer(
    question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig
) -> AnswerDraft:
    if not question.strip():
        raise ValueError("question is blank")
    items = generation.prepare(evidence)
    if not items:
        return generation.ABSTAIN
    raw = client.complete(config, generation.SYSTEM, generation.prompt(question, items))
    draft = generation.parse_answer(raw, items)
    if not draft.text:
        draft = generation.direct_submission_day(question, items, raw)
    if not draft.text:
        return generation.ABSTAIN

    by_id = {item.chunk.ref.chunk_id: item for item in items}
    cited = [by_id[key] for key in draft.cited_chunk_ids]
    review = client.complete(
        config, generation.REVIEW, generation.prompt(question, cited, answer=draft.text)
    )
    return draft if generation.approved(review) else generation.ABSTAIN
