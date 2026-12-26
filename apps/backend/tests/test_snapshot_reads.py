"""Public snapshot read lifecycle, parameter handling and frontend CORS."""

from time import monotonic, sleep

import pytest
from fastapi.testclient import TestClient

from apps.backend.mock_app import create_mock_app
from apps.backend.tests.test_api import (
    DOCUMENTS, PUBLISH, PUBLISH_PAYLOAD, UPDATE_PAYLOAD,
)


GRAPH = "/api/v1/knowledge-graph"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACERAG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.delenv("TRACERAG_HIPPO_CONFIG", raising=False)
    monkeypatch.setenv("TRACERAG_FRONTEND_ORIGINS", "http://127.0.0.1:5173")
    with TestClient(create_mock_app()) as client:
        yield client


def graph_ready(client, revision):
    deadline = monotonic() + 4
    while True:
        response = client.get(GRAPH, params={"as_of_revision": revision})
        if response.status_code != 503 or monotonic() >= deadline:
            assert response.status_code == 200, response.text
            return response.json()
        sleep(0.02)


def test_current_and_historical_reads_across_update_and_revocation(client):
    assert client.get(DOCUMENTS).json() == {"mode": "mock", "ledger_revision": 0, "items": []}
    empty = {"mode": "mock", "ledger_revision": 0, "nodes": [], "edges": [], "truncated": False}
    assert client.get(GRAPH).json() == empty
    original = client.post(PUBLISH, json=PUBLISH_PAYLOAD)
    updated = client.post(PUBLISH, json=UPDATE_PAYLOAD)
    assert original.status_code == updated.status_code == 201
    for revision, publication, day in ((1, original, "周五"), (2, updated, "周日")):
        docs = client.get(DOCUMENTS, params={"as_of_revision": revision}).json()
        assert docs["ledger_revision"] == revision and docs["items"] == [publication.json()["event"]["record"]]
        view = graph_ready(client, revision)
        assert {node["label"] for node in view["nodes"]} == {"课程实验", day}
        assert view["edges"][0]["evidence_refs"][0]["key"]["version"] == revision
    assert client.get(GRAPH).json() == view
    assert client.get(DOCUMENTS).json() == docs

    other = client.post(f"{DOCUMENTS}/aaa/versions", json={**PUBLISH_PAYLOAD, "operation_id": "aaa-publish"})
    assert other.status_code == 201
    assert [item["key"]["doc_id"] for item in client.get(DOCUMENTS).json()["items"]] == ["aaa", "course-notice"]
    for path in (PUBLISH + "/2/revoke", f"{DOCUMENTS}/aaa/versions/1/revoke"):
        assert client.post(path, json={"operation_id": path.split("/")[4] + "-end", "reason": "测试"}).status_code == 200
    assert client.get(DOCUMENTS).json() == {"mode": "mock", "ledger_revision": 5, "items": []}
    assert client.get(GRAPH).json() == {**empty, "ledger_revision": 5}
    assert graph_ready(client, 2) == view


@pytest.mark.parametrize("path, query", [
    (DOCUMENTS, "as_of_revision=-1"), (DOCUMENTS, "as_of_revision=9007199254740992"),
    (DOCUMENTS, "as_of_revision=1"), (GRAPH, "as_of_revision=1.0"),
    (GRAPH, "as_of_revision="), (GRAPH, "limit=0"), (GRAPH, "limit=501"),
    (GRAPH, "doc_id=bad.id"), (GRAPH, "as_of_revision=1"),
])
def test_invalid_queries_follow_public_error_contract(client, path, query):
    response = client.get(f"{path}?{query}")
    assert response.status_code == 400 and response.json()["code"] == "INVALID_REQUEST"


def test_snapshot_dependency_failure_and_frontend_origins(client, monkeypatch):
    def unavailable(**kwargs):
        raise ConnectionError("private ledger diagnostic")

    monkeypatch.setattr(client.app.state.ledger, "resolve", unavailable)
    for path in (DOCUMENTS, GRAPH):
        response = client.get(path, headers={"Origin": "http://127.0.0.1:5173"})
        assert response.status_code == 503 and response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        assert "private ledger diagnostic" not in response.text
        assert response.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
        blocked = client.get(path, headers={"Origin": "http://localhost:5173"})
        assert "access-control-allow-origin" not in blocked.headers
    preflight = client.options(PUBLISH, headers={
        "Origin": "http://127.0.0.1:5173", "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "content-type",
    })
    assert preflight.status_code == 200
    monkeypatch.setenv("TRACERAG_FRONTEND_ORIGINS", "*")
    with pytest.raises(ValueError, match="explicit HTTP"):
        create_mock_app()
