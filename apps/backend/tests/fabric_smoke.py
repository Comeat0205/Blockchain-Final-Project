"""Opt-in Fabric acceptance. Run only against a dedicated ledger with no active documents."""

import hashlib
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from fastapi.testclient import TestClient

from apps.backend.errors import ApiError
from apps.backend.fabric_app import create_fabric_app
from apps.backend.gateway_client import FabricLedgerGateway


def exercise(client: TestClient, ledger: FabricLedgerGateway, runtime_dir: Path) -> tuple[int, int, int]:
    initial = ledger.resolve(as_of_revision=None)
    if initial.records:
        raise RuntimeError("Acceptance requires an isolated ledger with no active documents.")
    doc_id = f"a3a-{uuid4().hex[:16]}"
    path = f"/api/v1/documents/{doc_id}"
    publish = {
        "operation_id": f"{doc_id}-v1", "expected_version": None,
        "content": "课程实验提交窗口为周五。", "source": {"title": "中文联调公告", "uri": None},
        "depends_on": [],
    }

    first = client.post(path + "/versions", json=publish)
    first.raise_for_status()
    assert first.status_code == 201 and first.json()["mode"] == "fabric"
    v1 = first.json()["event"]
    r1 = v1["revision"]
    content = publish["content"].encode("utf-8")
    digest = hashlib.sha256(content).hexdigest()
    assert r1 == initial.ledger_revision + 1
    assert v1["tx_id"] == v1["record"]["publication_tx_id"]
    assert v1["record"]["source"] == publish["source"]
    assert v1["record"]["content_hash"] == digest
    assert (runtime_dir / "documents" / digest).read_bytes() == content
    replay = client.post(path + "/versions", json=publish)
    assert replay.status_code == 201 and replay.json() == first.json()

    update = {**publish, "operation_id": f"{doc_id}-v2", "expected_version": 1,
              "content": "课程实验提交窗口为周日。"}
    second = client.post(path + "/versions", json=update)
    second.raise_for_status()
    v2 = second.json()["event"]
    r2 = v2["revision"]
    assert r2 == r1 + 1 and v2["record"]["key"]["version"] == 2 and v2["tx_id"] != v1["tx_id"]
    for payload, code in (
        ({**publish, "content": "变更请求"}, "OPERATION_CONFLICT"),
        ({**update, "operation_id": f"{doc_id}-stale"}, "VERSION_CONFLICT"),
    ):
        rejection = client.post(path + "/versions", json=payload)
        assert rejection.status_code == 409 and rejection.json()["code"] == code

    revoke = {"operation_id": f"{doc_id}-revoke", "reason": "测试撤销"}
    third = client.post(path + "/versions/2/revoke", json=revoke)
    third.raise_for_status()
    canceled = third.json()["event"]
    r3 = canceled["revision"]
    assert r3 == r2 + 1 and canceled["reason"] == revoke["reason"] and canceled["tx_id"] != v2["tx_id"]
    assert client.post(path + "/versions/2/revoke", json=revoke).json() == third.json()
    assert not ledger.resolve(as_of_revision=None).records
    for revision, version in ((r1, 1), (r2, 2)):
        snapshot = ledger.resolve(as_of_revision=revision)
        assert snapshot.ledger_revision == revision and snapshot.records[0].key.version == version
    history = client.get(path + "/history")
    history.raise_for_status()
    assert history.json() == {"mode": "fabric", "events": [v1, v2, canceled]}

    question = "课程实验在哪一天提交？"
    for revision, answer in ((r1, "周五"), (r2, "周日")):
        deadline = time.monotonic() + 5
        while True:
            result = client.post("/api/v1/query", json={"question": question, "as_of_revision": revision})
            if result.status_code != 503 or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        result.raise_for_status()
        assert result.headers["x-tracerag-knowledge-mode"] == "mock"
        data = result.json()
        assert data["mode"] == "fabric" and data["answer"] == f"【模拟问答】{answer}"
        ref = data["citations"][0]["ref"]
        for at, verdict in ((revision, "verified"), (r3, "rejected")):
            check = client.post("/api/v1/citations/verify", json={"ref": ref, "ledger_revision": at})
            check.raise_for_status()
            assert check.json()["verdict"] == verdict
    assert client.post("/api/v1/query", json={"question": question}).json()["status"] == "insufficient_evidence"
    return r1, r2, r3


def main() -> None:
    from unittest.mock import patch

    url = os.environ.get("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081")
    unauthorized = FabricLedgerGateway(url, f"intentional-invalid-{uuid4().hex}")
    try:
        unauthorized.resolve(as_of_revision=None)
    except ApiError as exc:
        assert (exc.status, exc.code) == (503, "DEPENDENCY_UNAVAILABLE")
        assert "credentials" in exc.message
    else:
        raise AssertionError("Gateway accepted an invalid credential")
    finally:
        unauthorized.close()

    with TemporaryDirectory() as directory, patch.dict(os.environ, {"TRACERAG_RUNTIME_DIR": directory}):
        app = create_fabric_app()
        with TestClient(app) as client:
            revisions = exercise(client, app.state.ledger, Path(directory))
            doc_id = app.state.ledger.resolve(as_of_revision=revisions[0]).records[0].key.doc_id
            events = app.state.ledger.history(doc_id).events
    print(f"Real Fabric committed and confirmed revisions {revisions}; knowledge and generation were mock.")
    for event in events:
        print(f"R{event.revision} {event.kind}: {event.tx_id}")


if __name__ == "__main__":
    main()
