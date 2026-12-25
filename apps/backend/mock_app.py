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


def load_local_settings() -> tuple[HippoRagConfig, Path]:
    settings = Path(
        os.environ.get("TRACERAG_HIPPO_CONFIG", PROJECT_ROOT / "infrastructure/hipporag.example.json")
    )
    config = HippoRagConfig(**json.loads(settings.read_text(encoding="utf-8")))
    return config, Path(os.environ.get("TRACERAG_RUNTIME_DIR", PROJECT_ROOT / "runtime"))


def create_mock_app() -> FastAPI:
    config, runtime_dir = load_local_settings()
    return create_app(
        indexer=MockIndexer(),
        retrieval=MockRetrieval(),
        ledger=MockLedgerGateway(),
        config=config,
        runtime_dir=runtime_dir,
        mode="mock",
    )
