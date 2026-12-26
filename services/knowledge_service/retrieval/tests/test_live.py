"""Optional paid smoke tests. Only synthetic course notices are sent to the model."""

import json
import os
from pathlib import Path
from time import monotonic, sleep

import pytest

from contracts.models import HippoRagConfig
from services.knowledge_service.retrieval.strategy import Retrieval

ROOT = Path(__file__).resolve().parents[4]
MODE = os.getenv("TRACERAG_C_LIVE", "")


def exercise(tmp_path, config, indexer):
    from fastapi.testclient import TestClient
    from apps.backend.app import create_app
    from apps.backend.mock_ledger import MockLedgerGateway

    samples = json.loads((ROOT / "datasets/samples/documents.json").read_text("utf-8"))
    app = create_app(indexer=indexer, retrieval=Retrieval(config), ledger=MockLedgerGateway(),
                     config=config, runtime_dir=tmp_path, mode="mock")
    with TestClient(app) as session:
        for version, day in [(1, "周五"), (2, "周日")]:
            published = session.post("/api/v1/documents/course-notice/versions",
                                     json=samples["operations"][version - 1]["payload"])
            assert published.status_code == 201, published.text
            deadline = monotonic() + 240
            while True:
                result = session.post("/api/v1/query", json={
                    "question": "课程实验在哪一天提交？", "top_k": 1, "as_of_revision": version,
                })
                if result.status_code != 503 or monotonic() >= deadline:
                    break
                # Retry asynchronous index builds only. Never retry paid generation failures.
                if result.json().get("message") not in ("Index view is not ready.", "Index view is building."):
                    break
                sleep(0.25)
            assert result.status_code == 200, result.text
            body = result.json()
            assert body["mode"] == "mock" and body["ledger_revision"] == version
            assert body["status"] == "answered" and day in body["answer"], body
            citation, = body["citations"]
            assert citation["ref"]["chunk_id"] == f"course-notice:v{version}:b0-36"
            assert day in citation["text"] and citation["publication_tx_id"] is None


@pytest.mark.skipif(MODE not in {"llm", "full"}, reason="live model calls are opt-in")
def test_live_notice(tmp_path):
    if not os.getenv("OPENAI_API_KEY"):
        pytest.fail("Set OPENAI_API_KEY for the configured provider")
    path = Path(os.getenv("TRACERAG_HIPPO_CONFIG", ROOT / "infrastructure/hipporag.example.json"))
    config = HippoRagConfig(**json.loads(path.read_text(encoding="utf-8-sig")))
    if MODE == "full":
        from services.knowledge_service.indexing import api as indexer
        import hipporag  # noqa: F401  make missing upstream fail before publishing
    else:
        from apps.backend.mock_knowledge import MockIndexer
        indexer = MockIndexer()
    exercise(tmp_path, config, indexer)
