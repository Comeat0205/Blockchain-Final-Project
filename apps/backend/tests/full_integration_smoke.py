"""Opt-in live acceptance on an isolated Fabric ledger using synthetic documents."""

import json
import logging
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
from apps.backend.hipporag_app import create_full_app
from services.knowledge_service.retrieval import client as model


NOTICE = "课程实验在哪一天提交？"
OFFICE = "区块链课程负责学院的办公室在哪里？"


def query(client, question, *, revision=None, top_k=1):
    deadline = monotonic() + 240
    while True:
        response = client.post("/api/v1/query", json={
            "question": question, "as_of_revision": revision, "top_k": top_k,
        })
        if response.status_code != 503 or response.json().get("message") not in (
            "Index view is not ready.", "Index view is building.",
        ) or monotonic() >= deadline:
            break
        sleep(0.25)
    body = response.json()
    assert response.status_code == 200, f"Query failed at HTTP {response.status_code}: {body.get('code')}"
    assert response.headers["x-tracerag-retrieval-mode"] == "hipporag"
    assert response.headers["x-tracerag-generation-mode"] == "bailian"
    assert body["mode"] == "fabric"
    return body


def change(client, doc_id, version, *, content=None):
    path = f"/api/v1/documents/{doc_id}/versions"
    if content is None:
        response = client.post(path + f"/{version}/revoke", json={
            "operation_id": f"{doc_id}-revoke-{version}", "reason": "全真实联调结束",
        })
        status = 200
    else:
        response = client.post(path, json={
            "operation_id": f"{doc_id}-v{version}", "expected_version": version - 1 or None,
            "content": content, "source": {"title": "全真实联调公告", "uri": None}, "depends_on": [],
        })
        status = 201
    assert response.status_code == status, f"Ledger write returned HTTP {response.status_code}"
    event = response.json()["event"]
    assert event["tx_id"] and event["revision"] > 0, "Missing committed transaction receipt"
    return event


def check_answer(body, revision, expected_answer, sources):
    assert body["ledger_revision"] == revision
    assert body["status"] == "answered", f"R{revision}: model abstained for {expected_answer}"
    assert expected_answer in body["answer"], f"R{revision}: expected {expected_answer} in answer"
    citations = body["citations"]
    assert len(citations) == len(sources)
    for citation in citations:
        ref = citation["ref"]
        key = (ref["key"]["doc_id"], ref["key"]["version"])
        raw, tx_id = sources.pop(key)
        piece = raw[ref["start_byte"]:ref["end_byte"]]
        assert piece.decode("utf-8") == citation["text"]
        assert sha256(piece).hexdigest() == ref["chunk_hash"]
        assert sha256(raw).hexdigest() == citation["content_hash"]
        assert citation["publication_tx_id"] == tx_id
    assert not sources
    return citations[0]["ref"]


def check_verdict(client, ref, revision, expected):
    result = client.post("/api/v1/citations/verify", json={"ref": ref, "ledger_revision": revision})
    assert result.status_code == 200 and result.json()["mode"] == "fabric"
    assert result.json()["verdict"] == expected


def exercise(client, app, runtime, initial, doc_ids):
    notice, owner, office = doc_ids
    friday = "课程实验提交窗口为周五。"
    sunday = "课程实验提交窗口为周日。"
    first = change(client, notice, 1, content=friday)
    r1 = first["revision"]
    assert r1 == initial + 1
    ref1 = check_answer(query(client, NOTICE), r1, "周五", {
        (notice, 1): (friday.encode(), first["tx_id"]),
    })

    second = change(client, notice, 2, content=sunday)
    r2 = second["revision"]
    assert r2 == r1 + 1
    raw = sunday.encode()
    ref2 = check_answer(query(client, NOTICE), r2, "周日", {(notice, 2): (raw, second["tx_id"])})
    check_answer(query(client, NOTICE, revision=r1), r1, "周五", {
        (notice, 1): (friday.encode(), first["tx_id"]),
    })
    check_verdict(client, ref1, r1, "verified")
    check_verdict(client, ref1, r2, "rejected")
    print(f"R{r1} / R{r2}: real publication, update, historical answer and citation verification passed.")

    original = Path(runtime) / "documents" / sha256(raw).hexdigest()
    try:
        original.write_bytes(b"tampered fixture")
        with patch.object(model, "complete", wraps=model.complete) as generation:
            assert query(client, NOTICE)["status"] == "insufficient_evidence"
            generation.assert_not_called()
        check_verdict(client, ref2, r2, "rejected")
    finally:
        original.write_bytes(raw)
    check_verdict(client, ref2, r2, "verified")

    for target, name, fault in (
        (model, "complete", model.ModelUnavailable("private fault fixture")),
        (app.state.ledger, "resolve", TimeoutError("private fault fixture")),
    ):
        with patch.object(target, name, side_effect=fault) as failed:
            response = client.post("/api/v1/query", json={"question": NOTICE, "top_k": 1})
            failed.assert_called_once()
        assert response.status_code == 503 and response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        assert "private fault fixture" not in response.text
    print("Tamper rejection and injected provider/ledger failure handling passed.")

    revoked = change(client, notice, 2)["revision"]
    assert revoked == r2 + 1
    empty = query(client, NOTICE)
    assert empty["ledger_revision"] == revoked and empty["status"] == "insufficient_evidence"
    check_verdict(client, ref2, revoked, "rejected")
    check_answer(query(client, NOTICE, revision=r2), r2, "周日", {
        (notice, 2): (raw, second["tx_id"]),
    })
    print(f"R{revoked}: real revocation, empty latest view and historical answer passed.")

    owner_text = "区块链课程由软件学院负责。"
    office_text = "软件学院办公室位于A楼。"
    owner_event = change(client, owner, 1, content=owner_text)
    office_event = change(client, office, 1, content=office_text)
    multi = office_event["revision"]
    assert owner_event["revision"] == revoked + 1 and multi == revoked + 2
    answer = query(client, OFFICE, top_k=2)
    for citation in answer["citations"]:
        check_verdict(client, citation["ref"], multi, "verified")
    check_answer(answer, multi, "A楼", {
        (owner, 1): (owner_text.encode(), owner_event["tx_id"]),
        (office, 1): (office_text.encode(), office_event["tx_id"]),
    })
    assert query(client, OFFICE, top_k=1)["status"] == "insufficient_evidence"
    print(f"R{multi}: real multi-hop retrieval and model review passed with two verified sources.")


def main():
    try:
        config, _ = load_bailian_settings()
        bailian_api_key()
    except (OSError, ValueError, TypeError):
        raise SystemExit("Set TRACERAG_HIPPO_CONFIG and OPENAI_API_KEY in this session.") from None
    token = os.environ.get("TRACERAG_GATEWAY_TOKEN")
    if not token:
        raise SystemExit("Set TRACERAG_GATEWAY_TOKEN for the isolated Fabric test network.")
    logging.disable(logging.CRITICAL)
    try:
        reply = model.complete(
            config, '只输出 JSON 对象 {"ok":true}。', "请返回测试 JSON。",
        )
        if json.loads(reply) != {"ok": True}:
            raise ValueError
    except (model.ModelUnavailable, ValueError):
        raise SystemExit("C's Bailian Chat Completions JSON-mode preflight failed.") from None
    print("C's real Bailian JSON-mode preflight passed.")

    doc_ids = tuple(f"full-{uuid4().hex[:12]}-{suffix}" for suffix in ("notice", "owner", "office"))
    gateway = FabricLedgerGateway(os.environ.get("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081"), token)
    try:
        initial = gateway.resolve(as_of_revision=None)
        if initial.records:
            raise SystemExit("Live acceptance requires an isolated ledger with no active documents.")
        try:
            with TemporaryDirectory() as runtime, patch.dict(os.environ, {"TRACERAG_RUNTIME_DIR": runtime}):
                app = create_full_app()
                with TestClient(app) as client:
                    exercise(client, app, runtime, initial.ledger_revision, doc_ids)
        finally:
            for record in gateway.resolve(as_of_revision=None).records:
                if record.key.doc_id in doc_ids:
                    gateway.revoke(record.key, operation_id=f"{record.key.doc_id}-cleanup", reason="清理验收文档")
    finally:
        gateway.close()
    print("Live Fabric, HippoRAG and Bailian generation acceptance passed.")


if __name__ == "__main__":
    main()
