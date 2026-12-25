"""Stage 3A launcher with real Fabric and simulated knowledge adapters."""

import os
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Sequence

import httpx
from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool

from contracts.models import AnswerDraft, HippoRagConfig, VerifiedEvidence

from .app import HEALTH_PATH, QUERY_PATH, create_app
from .gateway_client import FabricLedgerGateway
from .mock_app import load_local_settings
from .mock_knowledge import MockIndexer, MockRetrieval


class HybridMockRetrieval(MockRetrieval):
    def generate_answer(
        self, question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig,
        *, max_citations: int = 20,
    ) -> AnswerDraft:
        draft = super().generate_answer(question, evidence, config, max_citations=max_citations)
        if draft.text is None:
            return draft
        return replace(draft, text=f"【模拟问答】{draft.text}")


def create_fabric_app(*, transport: httpx.BaseTransport | None = None) -> FastAPI:
    config, runtime_dir = load_local_settings()
    ledger = FabricLedgerGateway(
        os.environ.get("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081"),
        os.environ.get("TRACERAG_GATEWAY_TOKEN", ""),
        transport=transport,
    )
    app = create_app(
        indexer=MockIndexer(), retrieval=HybridMockRetrieval(), ledger=ledger,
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
    async def label_simulated_knowledge(request: Request, call_next):
        response = await call_next(request)
        if request.url.path in (HEALTH_PATH, QUERY_PATH):
            response.headers["X-TraceRAG-Knowledge-Mode"] = "mock"
        return response

    return app
