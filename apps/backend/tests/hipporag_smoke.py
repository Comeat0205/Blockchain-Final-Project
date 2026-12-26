"""Opt-in acceptance with real Fabric and HippoRAG on an isolated ledger."""

import json
import os
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from apps.backend.bailian_config import bailian_api_key, load_bailian_settings
from apps.backend.gateway_client import FabricLedgerGateway
from apps.backend.hipporag_app import create_hipporag_app
from contracts.models import VersionDigest
from services.knowledge_service.indexing import api as indexing


def ask(client: TestClient, revision: int | None = None) -> dict:
    deadline = monotonic() + 120
    while True:
        response = client.post("/api/v1/query", json={
            "question": "课程实验在哪一天提交？", "as_of_revision": revision, "top_k": 2,
        })
        retryable = response.status_code == 503 and response.json()["message"] in (
            "Index view is not ready.", "Index view is building.",
        )
        if not retryable or monotonic() >= deadline:
            response.raise_for_status()
            assert response.headers["x-tracerag-retrieval-mode"] == "hipporag"
            assert response.headers["x-tracerag-generation-mode"] == "mock"
            return response.json()
        sleep(0.25)


def check_answer(answer: dict, raw: bytes, version: int, weekday: str) -> dict:
    assert answer["mode"] == "fabric" and answer["answer"] == f"【HippoRAG 检索，模拟生成】{weekday}"
    citation, = answer["citations"]
    ref = citation["ref"]
    assert ref["key"]["version"] == version and citation["content_hash"] == sha256(raw).hexdigest()
    fragment = raw[ref["start_byte"]:ref["end_byte"]]
    assert fragment.decode("utf-8") == citation["text"] and sha256(fragment).hexdigest() == ref["chunk_hash"]
    return ref


def main() -> None:
    try:
        config, _ = load_bailian_settings()
        bailian_api_key()
    except (OSError, ValueError, TypeError):
        raise SystemExit("Configure TRACERAG_HIPPO_CONFIG and the Bailian OPENAI_API_KEY before the live test.") from None
    gateway = FabricLedgerGateway(
        os.environ.get("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081"),
        os.environ.get("TRACERAG_GATEWAY_TOKEN", ""),
    )
    doc_id = f"a3b-{uuid4().hex[:16]}"
    path = f"/api/v1/documents/{doc_id}/versions"
    started = False
    try:
        initial = gateway.resolve(as_of_revision=None)
        if initial.records:
            raise SystemExit("Live acceptance needs an isolated ledger with no active documents.")
        with TemporaryDirectory() as runtime, patch.dict(os.environ, {"TRACERAG_RUNTIME_DIR": runtime}):
            app = create_hipporag_app()
            views = []
            started = True
            with (
                patch.object(app.state.indexer, "build_index", wraps=app.state.indexer.build_index) as builds,
                TestClient(app) as client,
            ):
                for version, weekday in ((1, "周五"), (2, "周日")):
                    text = f"课程实验提交窗口为{weekday}。"
                    raw = text.encode("utf-8")
                    result = client.post(path, json={
                        "operation_id": f"{doc_id}-v{version}", "expected_version": version - 1 or None,
                        "content": text, "source": {"title": "阶段 3B 真实索引验收", "uri": None},
                        "depends_on": [],
                    })
                    result.raise_for_status()
                    event = result.json()["event"]
                    assert result.status_code == 201 and event["tx_id"]
                    revision = event["revision"]
                    assert revision == initial.ledger_revision + version
                    answer = ask(client)
                    assert answer["ledger_revision"] == revision
                    ref = check_answer(answer, raw, version, weekday)
                    record, = gateway.resolve(as_of_revision=revision).records
                    expected = indexing.compute_index_id([VersionDigest(record.key, record.content_hash)], config)
                    manifest_path = Path(runtime) / "indexes" / expected / "manifest.json"
                    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    assert manifest["index_id"] == expected
                    assert manifest["config_id"] == indexing.compute_config_id(config)
                    assert manifest["versions"] == [{
                        "doc_id": doc_id, "version": version, "content_hash": sha256(raw).hexdigest(),
                    }]
                    assert ask(client) == answer and builds.call_count == version
                    views.append((revision, answer, ref, expected, manifest_path, manifest_path.stat().st_mtime_ns))

            restarted = create_hipporag_app()
            with (
                patch.object(restarted.state.indexer, "build_index", wraps=restarted.state.indexer.build_index) as builds,
                TestClient(restarted) as client,
            ):
                for revision, answer, _, _, manifest_path, mtime in views:
                    assert ask(client, revision) == answer
                    assert manifest_path.stat().st_mtime_ns == mtime
                builds.assert_not_called()
                result = client.post(path + "/2/revoke", json={"operation_id": f"{doc_id}-end", "reason": "验收结束"})
                result.raise_for_status()
                latest = result.json()["event"]["revision"]
                assert latest == initial.ledger_revision + 3
                assert not gateway.resolve(as_of_revision=None).records
                assert ask(client)["status"] == "insufficient_evidence"
                for revision, _, ref, index_id, _, _ in views:
                    for at, verdict in ((revision, "verified"), (latest, "rejected")):
                        check = client.post("/api/v1/citations/verify", json={"ref": ref, "ledger_revision": at})
                        check.raise_for_status()
                        assert check.json()["verdict"] == verdict
                    print(f"R{revision} persisted and reloaded real index {index_id}")
                builds.assert_not_called()
    finally:
        try:
            if started:
                for record in gateway.resolve(as_of_revision=None).records:
                    if record.key.doc_id == doc_id:
                        gateway.revoke(record.key, operation_id=f"{doc_id}-cleanup", reason="清理验收文档")
        finally:
            gateway.close()
    print("Live Fabric and HippoRAG acceptance passed; answer generation used Mock C.")


if __name__ == "__main__":
    main()
