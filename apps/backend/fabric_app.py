"""Stage 3A launcher with real Fabric and simulated knowledge adapters."""

import os
from contextlib import asynccontextmanager
from dataclasses import replace
from pathlib import Path
from typing import Literal, Sequence

import httpx
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from contracts.models import AnswerDraft, HippoRagConfig, VerifiedEvidence

from .app import GRAPH_PATH, HEALTH_PATH, QUERY_PATH, create_app
from .gateway_client import FabricLedgerGateway
from .mock_app import load_local_settings
from .mock_knowledge import MockIndexer, MockRetrieval
from .ports import CitationGenerator, SnapshotIndexer


class HybridMockRetrieval(MockRetrieval):
    def __init__(self, *, label: str = "【模拟问答】") -> None:
        self.label = label

    def generate_answer(
        self, question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig,
        *, max_citations: int = 20,
    ) -> AnswerDraft:
        draft = super().generate_answer(question, evidence, config, max_citations=max_citations)
        if draft.text is None:
            return draft
        return replace(draft, text=f"{self.label}{draft.text}")


def create_fabric_app(*, transport: httpx.BaseTransport | None = None) -> FastAPI:
    return create_fabric_backend(MockIndexer(), retrieval_mode="mock", transport=transport)


def create_fabric_backend(
    indexer: SnapshotIndexer, *, retrieval_mode: Literal["mock", "hipporag"],
    transport: httpx.BaseTransport | None = None,
    settings: tuple[HippoRagConfig, Path] | None = None,
    retrieval: CitationGenerator | None = None,
) -> FastAPI:
    config, runtime_dir = settings if settings is not None else load_local_settings()
    ledger = FabricLedgerGateway(
        os.environ.get("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081"),
        os.environ.get("TRACERAG_GATEWAY_TOKEN", ""),
        transport=transport,
    )
    generation_mode = "bailian"
    if retrieval is None:
        generation_mode = "mock"
        label = "【模拟问答】" if retrieval_mode == "mock" else "【HippoRAG 检索，模拟生成】"
        retrieval = HybridMockRetrieval(label=label)
    app = create_app(
        indexer=indexer, retrieval=retrieval, ledger=ledger,
        config=config, runtime_dir=runtime_dir, mode="fabric",
    )
    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            async with original_lifespan(application):
                yield
        finally:
            await run_in_threadpool(ledger.close)

    app.router.lifespan_context = lifespan

    @app.middleware("http")
    async def label_knowledge_modes(request: Request, call_next):
        response = await call_next(request)
        if request.url.path in (HEALTH_PATH, QUERY_PATH, GRAPH_PATH):
            response.headers["X-TraceRAG-Knowledge-Mode"] = retrieval_mode
        if request.url.path in (HEALTH_PATH, QUERY_PATH):
            response.headers["X-TraceRAG-Retrieval-Mode"] = retrieval_mode
            response.headers["X-TraceRAG-Generation-Mode"] = generation_mode
        return response

    return app
