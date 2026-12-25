"""C implements ranking and generation as independent operations."""

from typing import Sequence

from contracts.models import (
    AnswerDraft, CandidateEvidence, HippoRagConfig, SharedIndex, VerifiedEvidence,
)


def retrieve_evidence(
    question: str, index: SharedIndex, *, limit: int
) -> Sequence[CandidateEvidence]:
    raise NotImplementedError("C: rank candidate evidence using B's shared index")


def generate_answer(
    question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig
) -> AnswerDraft:
    raise NotImplementedError("C: generate using the evidence approved by A")
