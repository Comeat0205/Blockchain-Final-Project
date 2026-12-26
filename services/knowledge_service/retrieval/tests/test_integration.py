"""Offline HTTP integration. No network, real Fabric transaction or model inference."""

import json
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import Mock

import pytest

httpx = pytest.importorskip("httpx")
pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from apps.backend.app import create_app
from apps.backend.gateway_client import FabricLedgerGateway
from apps.backend.mock_ledger import MockLedgerGateway
from apps.backend.tests.test_gateway_client import SimulatedWire, _TOKEN
from services.knowledge_service.indexing import api as indexing
from services.knowledge_service.indexing.tests.test_load_index import BAILIAN_CONFIG, mocked_runtime
from services.knowledge_service.retrieval import backend, client
from services.knowledge_service.retrieval.strategy import EXTRACT, Retrieval

ROOT = Path(__file__).resolve().parents[4]
NOTICE = "/api/v1/documents/course-notice/versions"
QUESTION = "课程实验在哪一天提交？"
OPS = json.loads((ROOT / "datasets/samples/documents.json").read_text("utf-8"))["operations"]


@pytest.fixture
def service(tmp_path, mocked_runtime, request):
    variant = getattr(request, "param", False)
    wire = variant is True
    retrieval = Retrieval(BAILIAN_CONFIG) if variant == "full" else backend
    ledger = FabricLedgerGateway(
        "http://127.0.0.1:8081", _TOKEN, transport=httpx.MockTransport(SimulatedWire()),
    ) if wire else MockLedgerGateway()
    try:
        app = create_app(
            indexer=indexing, retrieval=retrieval, ledger=ledger, config=BAILIAN_CONFIG,
            runtime_dir=tmp_path, mode="fabric" if wire else "mock",
        )
        with TestClient(app) as session:
            yield session
    finally:
        if wire:
            ledger.close()


def query(session, revision=None, question=QUESTION, k=1):
    end = monotonic() + 5
    while True:
        result = session.post("/api/v1/query", json={
            "question": question, "as_of_revision": revision, "top_k": k,
        })
        if result.status_code != 503 or monotonic() >= end:
            assert result.status_code == 200, result.text
            return result.json()
        sleep(0.03)


def reply(text, rows):
    return json.dumps({"status": "supported", "claims": [{
        "text": text, "sources": [{"id": row["id"], "quote": row["text"]} for row in rows],
    }]})


@pytest.mark.parametrize("service", [False, True], indirect=True, ids=["mock", "simulated-wire"])
def test_notice_roundtrip(service, monkeypatch):
    def completion(config, system, user):
        assert config == BAILIAN_CONFIG
        body = json.loads(user)
        row, = body["evidence"]
        if "answer" in body:
            return '{"supported":true}'
        return reply(row["text"], [row])

    monkeypatch.setattr(client, "complete", completion)
    results = []
    for i, day in enumerate(["周五", "周日"]):
        assert service.post(NOTICE, json=OPS[i]["payload"]).status_code == 201
        result = query(service)
        results.append(result)
        assert result["ledger_revision"] == i + 1
        assert result["answer"] == f"课程实验提交窗口为{day}。[1]"
        assert result["citations"][0]["ref"]["chunk_id"] == f"course-notice:v{i+1}:b0-36"
    assert service.post(NOTICE + "/2/revoke", json=OPS[2]["payload"]).status_code == 200
    assert query(service)["status"] == "insufficient_evidence"
    assert [query(service, i) for i in (1, 2)] == results

    # The simulated HTTP gateway exercises the Fabric code path with fake tx IDs only.
    ref = results[0]["citations"][0]["ref"]
    for rev, verdict in [(1, "verified"), (2, "rejected"), (3, "rejected")]:
        check = service.post("/api/v1/citations/verify", json={"ref": ref, "ledger_revision": rev})
        assert check.status_code == 200
        expected = "mock" if results[0]["mode"] == "mock" else verdict
        assert check.json()["verdict"] == expected


def test_model_failure_is_not_an_abstention(service, monkeypatch):
    assert service.post(NOTICE, json=OPS[0]["payload"]).status_code == 201
    model = Mock(return_value='{"status":"insufficient"}')
    monkeypatch.setattr(client, "complete", model)
    assert query(service, question="课程实验在哪里提交？")["status"] == "insufficient_evidence"
    model.assert_called_once()
    model.side_effect = client.ModelUnavailable("test outage")
    result = service.post("/api/v1/query", json={"question": QUESTION, "top_k": 1})
    assert result.status_code == 503
    assert result.json()["code"] == "DEPENDENCY_UNAVAILABLE"


def test_two_hop_source_switch(service, monkeypatch):
    def publish(doc, text, previous=None):
        payload = dict(OPS[0]["payload"], content=text, expected_version=previous,
                       operation_id=f"publish-{doc}-{previous or 0}")
        url = f"/api/v1/documents/{doc}/versions"
        result = service.post(url, json=payload)
        assert result.status_code == 201, result.text

    def completion(config, system, user):
        body = json.loads(user)
        if "answer" in body:
            return '{"supported":true}'
        rows = body["evidence"]
        for row in rows:
            if row["text"].startswith("区块链课程由"):
                school = row["text"].removeprefix("区块链课程由").removesuffix("负责。")
                office = next(r for r in rows if r["text"].startswith(school))
                return reply(office["text"][-3:-1], [row, office])
        return '{"status":"insufficient"}'

    monkeypatch.setattr(client, "complete", completion)
    publish("B", "软件学院办公室位于A楼。")
    publish("C", "计算机学院办公室位于B楼。")
    publish("A", "区块链课程由软件学院负责。")
    publish("A", "区块链课程由计算机学院负责。", 1)
    url = "/api/v1/documents/A/versions/2/revoke"
    assert service.post(url, json=OPS[2]["payload"]).status_code == 200
    for rev, building, doc in [(3, "A楼", "B"), (4, "B楼", "C"), (5, None, None), (3, "A楼", "B")]:
        result = query(service, rev, "区块链课程负责学院的办公室在哪里？", 3)
        if not building:
            assert result["status"] == "insufficient_evidence" and not result["citations"]
            continue
        assert result["answer"] == building + "[1][2]"
        assert [c["ref"]["key"] for c in result["citations"]] == [
            {"doc_id": "A", "version": rev - 2}, {"doc_id": doc, "version": 1},
        ]


@pytest.mark.parametrize("use_b", [False, True])
@pytest.mark.parametrize("initial_refusal", [False, True])
def test_smoke_harness_offline(use_b, initial_refusal, tmp_path, mocked_runtime, monkeypatch):
    from apps.backend.mock_knowledge import MockIndexer
    from services.knowledge_service.retrieval.tests.test_live import exercise

    def completion(config, system, user):
        body = json.loads(user)
        if "answer" in body:
            return '{"supported":true}'
        if system == EXTRACT:
            return json.dumps({"kind": "other"})
        if initial_refusal:
            return json.dumps({"status": "insufficient"})
        return reply(body["evidence"][0]["text"], body["evidence"])

    monkeypatch.setattr(client, "complete", completion)
    exercise(tmp_path, BAILIAN_CONFIG, indexing if use_b else MockIndexer())


@pytest.mark.parametrize("service", ["full"], indirect=True)
def test_full_recovery_with_verified_sources(service, monkeypatch):
    review = Mock(return_value='{"supported":true}')
    monkeypatch.setattr(client, "complete", review)
    question = "区块链课程负责学院的办公室在哪里？"

    def publish(doc, text):
        payload = dict(OPS[0]["payload"], content=text, operation_id=f"add-{doc}")
        result = service.post(f"/api/v1/documents/{doc}/versions", json=payload)
        assert result.status_code == 201

    publish("a", "区块链课程由软件学院负责。")
    publish("b", "计算机学院办公室位于B楼。")
    publish("c", "软件学院办公室位于A楼。")
    original = query(service, question=question, k=2)
    assert original["answer"] == "A楼[1][2]"
    assert [c["ref"]["key"]["doc_id"] for c in original["citations"]] == ["a", "c"]
    assert query(service, question=question, k=1)["status"] == "insufficient_evidence"
    assert service.post("/api/v1/documents/a/versions/1/revoke",
                        json=OPS[2]["payload"]).status_code == 200
    assert query(service, question=question, k=2)["status"] == "insufficient_evidence"
    publish("d", "区块链课程由软件学院负责。")
    recovered = query(service, question=question, k=2)
    assert recovered["answer"] == original["answer"]
    assert [c["ref"]["key"]["doc_id"] for c in recovered["citations"]] == ["d", "c"]
    assert query(service, 3, question, k=2) == original
    assert review.call_count == 3
