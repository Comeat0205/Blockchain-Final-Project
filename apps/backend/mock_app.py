"""Local ASGI factory for the offline mock workflow."""

import json
import os
from pathlib import Path

from fastapi import FastAPI

from contracts.models import HippoRagConfig
from .app import create_app
from .mock_knowledge import MockIndexer, MockRetrieval
from .mock_ledger import MockLedgerGateway


PROJECT_ROOT = Path(__file__).resolve().parents[2]


def create_mock_app() -> FastAPI:
    settings = Path(
        os.environ.get("TRACERAG_HIPPO_CONFIG", PROJECT_ROOT / "infrastructure/hipporag.example.json")
    )
    return create_app(
        indexer=MockIndexer(),
        retrieval=MockRetrieval(),
        ledger=MockLedgerGateway(),
        config=HippoRagConfig(**json.loads(settings.read_text(encoding="utf-8"))),
        runtime_dir=Path(os.environ.get("TRACERAG_RUNTIME_DIR", PROJECT_ROOT / "runtime")),
        mode="mock",
    )
