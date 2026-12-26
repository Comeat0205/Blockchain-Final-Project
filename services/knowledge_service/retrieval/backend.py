"""Pass this module as retrieval= to apps.backend.app.create_app."""

from typing import Sequence

from contracts.models import AnswerDraft, HippoRagConfig, VerifiedEvidence

from . import api
from .api import retrieve_evidence

__all__ = ["retrieve_evidence", "generate_answer"]


def generate_answer(
    question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig,
    *, max_citations: int = 20,
) -> AnswerDraft:
    """Support A's CitationGenerator without changing the shared RetrievalService."""
    if type(max_citations) is not int or not 1 <= max_citations <= 20:
        raise ValueError("max_citations must be an integer from 1 to 20")
    draft = api.generate_answer(question, evidence, config)
    # Never truncate the support chain of a multi-hop answer.
    if len(draft.cited_chunk_ids) > max_citations:
        return AnswerDraft(None, ())
    return draft
