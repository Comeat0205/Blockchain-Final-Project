"""A-side extensions for the agreed phase 2 calls."""

from typing import Protocol, Sequence

from contracts.models import (
    AnswerDraft, HippoRagConfig, KnowledgeIndexer, RetrievalService,
    VerifiedEvidence, VersionDigest,
)


class SnapshotIndexer(KnowledgeIndexer, Protocol):
    def compute_index_id(
        self, versions: Sequence[VersionDigest], config: HippoRagConfig
    ) -> str: ...


class CitationGenerator(RetrievalService, Protocol):
    def generate_answer(
        self, question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig,
        *, max_citations: int = 20,
    ) -> AnswerDraft: ...
