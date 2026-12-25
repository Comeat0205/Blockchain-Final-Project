"""A's HTTP application entry point and dependency injection boundary."""

from pathlib import Path

from contracts.models import HippoRagConfig, KnowledgeIndexer, LedgerGateway, RetrievalService


def create_app(
    *,
    indexer: KnowledgeIndexer,
    retrieval: RetrievalService,
    ledger: LedgerGateway,
    config: HippoRagConfig,
    runtime_dir: Path,
):
    """Wire the public API to the injected adapters."""
    raise NotImplementedError("A: implement the public API and workflow orchestration")
