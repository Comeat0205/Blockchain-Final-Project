"""Offline integration of A with B's real parser and artifact code.

The Fabric HTTP boundary and HippoRAG model runtime are stubbed in this suite.
"""

import json
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import Mock

import httpx
import pytest
from fastapi.testclient import TestClient

from apps.backend.hipporag_app import create_full_app, create_hipporag_app
from apps.backend.tests.test_gateway_client import SimulatedWire, _TOKEN
from contracts.models import VersionDigest, VersionKey
from services.knowledge_service.indexing import api as indexing
from services.knowledge_service.indexing.tests.test_build_index import fake_hipporag_build


DOC = "/api/v1/documents/course-notice/versions"
QUESTION = "课程实验在哪一天提交？"
V1 = "课程实验提交窗口为周五。"
V2 = "课程实验提交窗口为周日。"


def publish(client, version, text):
    response = client.post(DOC, json={
        "operation_id": f"notices-{version}", "expected_version": version - 1 or None,
        "content": text, "source": {"title": "联调公告", "uri": None}, "depends_on": [],
    })
    assert response.status_code == 201, response.text
    return response.json()["event"]["revision"]


def query(client, revision=None):
    return client.post("/api/v1/query", json={"question": QUESTION, "as_of_revision": revision, "top_k": 2})


def ready(client, revision=None):
    deadline = monotonic() + 4
    while True:
        answer = query(client, revision)
        if answer.status_code != 503 or monotonic() >= deadline:
            break
        sleep(0.02)
    assert answer.status_code == 200, answer.text
    assert answer.headers["x-tracerag-retrieval-mode"] == "hipporag"
    assert answer.headers["x-tracerag-generation-mode"] == "mock"
    return answer.json()


def view_dir(root, config, version, text):
    digest = VersionDigest(VersionKey("course-notice", version), sha256(text.encode("utf-8")).hexdigest())
    return root / "indexes" / indexing.compute_index_id([digest], config)


@pytest.fixture
def hybrid(tmp_path, monkeypatch):
    pytest.importorskip("hipporag")
    monkeypatch.setenv("TRACERAG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv("TRACERAG_GATEWAY_TOKEN", _TOKEN)
    monkeypatch.setenv("TRACERAG_GATEWAY_URL", "http://127.0.0.1:8081")
    example = Path(__file__).resolve().parents[1] / "hipporag.bailian.example.json"
    local_config = tmp_path / "bailian-fixture.json"
    local_config.write_text(
        example.read_text(encoding="utf-8").replace("your-workspace-id", "offline-fixture"),
        encoding="utf-8",
    )
    monkeypatch.setenv("TRACERAG_HIPPO_CONFIG", str(local_config))
    wire = SimulatedWire()
    builds = []

    def build(passages, config, output_dir):
        builds.append(tuple(passages))
        return fake_hipporag_build(passages, config, output_dir)

    def open_fixture(save_dir, config):
        return json.loads((save_dir / "indexed_passages.json").read_text(encoding="utf-8"))

    monkeypatch.setattr("services.knowledge_service.indexing.builder.build_hipporag_index", build)
    monkeypatch.setattr("services.knowledge_service.indexing.loader.open_hipporag_index", open_fixture)
    monkeypatch.setattr(
        "services.knowledge_service.indexing.loader.retrieve_passages",
        lambda passages, question, limit: [(passage, 1.0) for passage in passages[:limit]],
    )

    def app(factory=create_hipporag_app):
        return factory(transport=httpx.MockTransport(wire))

    return app, builds


def test_b_artifacts_keep_versions_separate_and_reload_without_build(hybrid, tmp_path):
    make_app, builds = hybrid
    app = make_app()
    with TestClient(app) as client:
        r1 = publish(client, 1, V1)
        cold = query(client)
        assert cold.status_code == 503 and cold.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        first = ready(client)
        assert first["answer"] == "【HippoRAG 检索，模拟生成】周五"
        ref = first["citations"][0]["ref"]
        assert ref["key"]["version"] == 1 and ref["chunk_id"] == "course-notice:v1:b0-36"
        assert V1.encode("utf-8")[ref["start_byte"]:ref["end_byte"]].decode() == first["citations"][0]["text"]

        first_dir = view_dir(tmp_path, app.state.config, 1, V1)
        manifest = json.loads((first_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest["config_id"] == indexing.compute_config_id(app.state.config)
        assert manifest["versions"] == [{
            "doc_id": "course-notice", "version": 1, "content_hash": sha256(V1.encode("utf-8")).hexdigest(),
        }]
        assert ready(client) == first

        r2 = publish(client, 2, V2)
        second = ready(client)
        assert second["ledger_revision"] == r2 and second["answer"].endswith("周日")
        assert [item["ref"]["key"]["version"] for item in second["citations"]] == [2]
        assert view_dir(tmp_path, app.state.config, 2, V2).is_dir()
        assert builds == [(V1,), (V2,)]

    with TestClient(make_app()) as client:
        assert ready(client, r1) == first
        assert ready(client, r2) == second
        assert builds == [(V1,), (V2,)]
        revoked = client.post(DOC + "/2/revoke", json={"operation_id": "revoke", "reason": "测试撤销"})
        assert revoked.status_code == 200
        assert query(client).json()["status"] == "insufficient_evidence"
        assert ready(client, r1) == first
        check = client.post("/api/v1/citations/verify", json={"ledger_revision": r1, "ref": ref})
        assert check.json()["verdict"] == "verified"
        assert builds == [(V1,), (V2,)]


def test_corrupt_view_rebuilds_but_model_outage_preserves_cache(hybrid, tmp_path, monkeypatch):
    from openai import OpenAIError

    make_app, builds = hybrid
    app = make_app()
    with TestClient(app) as client:
        publish(client, 1, V1)
        ready(client)
        directory = view_dir(tmp_path, app.state.config, 1, V1)
        (directory / "source_map.json").write_text("invalid json", encoding="utf-8")
        assert query(client).status_code == 503
        assert ready(client)["status"] == "answered"
        assert builds == [(V1,), (V1,)]

        def unavailable(*args, **kwargs):
            raise OpenAIError("private model diagnostic")

        for phase in ("open_hipporag_index", "retrieve_passages"):
            with monkeypatch.context() as context:
                context.setattr(f"services.knowledge_service.indexing.loader.{phase}", unavailable)
                failure = query(client)
                assert failure.status_code == 503 and failure.json()["code"] == "DEPENDENCY_UNAVAILABLE"
                assert "private model diagnostic" not in failure.text
                assert directory.is_dir()
        assert ready(client)["status"] == "answered"
        assert builds == [(V1,), (V1,)]


def test_unverified_source_never_reaches_mock_c(hybrid, tmp_path, monkeypatch):
    make_app, _ = hybrid
    app = make_app()
    with TestClient(app) as client:
        publish(client, 1, V1)
        ready(client)
        original = app.state.retrieval.retrieve_evidence

        def must_not_generate(*args, **kwargs):
            pytest.fail("Unverified evidence reached Mock C")

        monkeypatch.setattr(app.state.retrieval, "generate_answer", must_not_generate)
        for damage in ("text", "offset"):
            def corrupt(question, index, *, limit):
                item = original(question, index, limit=limit)[0]
                chunk = item.chunk
                if damage == "text":
                    chunk = replace(chunk, text="篡改")
                else:
                    chunk = replace(chunk, ref=replace(chunk.ref, start_byte=1))
                return (replace(item, chunk=chunk),)

            with monkeypatch.context() as context:
                context.setattr(app.state.retrieval, "retrieve_evidence", corrupt)
                assert query(client).json()["status"] == "insufficient_evidence"

        raw = tmp_path / "documents" / sha256(V1.encode("utf-8")).hexdigest()
        raw.write_bytes(b"tampered")
        assert query(client).json()["status"] == "insufficient_evidence"


def test_failed_build_and_unreachable_ledger_return_dependency_errors(hybrid, tmp_path, monkeypatch):
    make_app, _ = hybrid
    app = make_app()
    with TestClient(app) as client:
        publish(client, 1, V1)

        def unavailable(*args, **kwargs):
            raise TimeoutError("private diagnostic")

        with monkeypatch.context() as context:
            context.setattr(app.state.ledger, "resolve", unavailable)
            result = query(client)
            assert result.status_code == 503 and result.json()["code"] == "DEPENDENCY_UNAVAILABLE"
            assert "private diagnostic" not in result.text

        monkeypatch.setattr("services.knowledge_service.indexing.builder.build_hipporag_index", unavailable)
        deadline = monotonic() + 4
        while True:
            result = query(client)
            assert result.status_code == 503 and result.json()["code"] == "DEPENDENCY_UNAVAILABLE"
            if result.json()["message"] == "Index build failed." or monotonic() >= deadline:
                break
            sleep(0.02)
        assert result.json()["message"] == "Index build failed."
        assert not view_dir(tmp_path, app.state.config, 1, V1).exists()


def test_full_launcher_routes_only_verified_evidence_to_c(hybrid, monkeypatch, tmp_path):
    from services.knowledge_service.retrieval import client as model, strategy

    monkeypatch.setenv("OPENAI_API_KEY", "offline-fixture")
    make_app, _ = hybrid
    app = make_app(create_full_app)
    assert isinstance(app.state.retrieval, strategy.Retrieval)
    assert app.state.retrieval.mode == "full"
    assert app.state.retrieval.config is app.state.config

    def complete(config, system, user):
        assert config is app.state.config
        payload = json.loads(user)
        row, = payload["evidence"]
        assert row["text"] == V1
        if system == strategy.EXTRACT:
            return '{"kind":"other"}'
        if "answer" in payload:
            return '{"supported":true}'
        return json.dumps({"status": "supported", "claims": [{
            "text": "周五", "sources": [{"id": row["id"], "quote": row["text"]}],
        }]})

    completion = Mock(side_effect=complete)
    monkeypatch.setattr(model, "complete", completion)
    with TestClient(app) as client:
        revision = publish(client, 1, V1)
        deadline = monotonic() + 4
        while True:
            response = query(client)
            if response.status_code != 503 or monotonic() >= deadline:
                break
            sleep(0.02)
        assert response.status_code == 200, response.text
        assert response.headers["x-tracerag-retrieval-mode"] == "hipporag"
        assert response.headers["x-tracerag-generation-mode"] == "bailian"
        assert response.json()["answer"] == "周五[1]"
        assert response.json()["ledger_revision"] == revision
        assert completion.call_count == 3

        completion.side_effect = model.ModelUnavailable("private model diagnostic")
        failure = query(client)
        assert failure.status_code == 503 and failure.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        assert failure.headers["x-tracerag-generation-mode"] == "bailian"
        assert "private model diagnostic" not in failure.text

        completion.reset_mock()
        original = tmp_path / "documents" / sha256(V1.encode("utf-8")).hexdigest()
        original.write_bytes(b"tampered")
        rejected = query(client)
        assert rejected.status_code == 200 and rejected.json()["status"] == "insufficient_evidence"
        completion.assert_not_called()


def test_full_launcher_requires_provider_key(hybrid, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    make_app, _ = hybrid
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        make_app(create_full_app)


def test_full_acceptance_harness_offline(hybrid, monkeypatch, tmp_path):
    from apps.backend.tests.full_integration_smoke import exercise
    from services.knowledge_service.retrieval import client as model, strategy

    monkeypatch.setenv("OPENAI_API_KEY", "offline-fixture")

    def complete(config, system, user):
        if system == strategy.EXTRACT:
            return '{"kind":"other"}'
        payload = json.loads(user)
        if system == strategy.REVIEW_PATH or "answer" in payload:
            return '{"supported":true}'
        row, = payload["evidence"]
        return json.dumps({"status": "supported", "claims": [{
            "text": row["text"], "sources": [{"id": row["id"], "quote": row["text"]}],
        }]})

    monkeypatch.setattr(model, "complete", complete)
    make_app, _ = hybrid
    app = make_app(create_full_app)
    with TestClient(app) as client:
        exercise(client, app, tmp_path, 0, ("notice", "owner", "office"))


def test_graph_reads_versioned_facts_with_all_verified_sources(hybrid, tmp_path, monkeypatch):
    make_app, builds = hybrid
    app = make_app()
    graph = "/api/v1/knowledge-graph"
    with TestClient(app) as client:
        r1 = publish(client, 1, V1)
        assert client.get(graph).status_code == 503
        ready(client)
        first = client.get(graph).json()
        assert first["ledger_revision"] == r1 and len(first["edges"]) == 1
        first_edge = first["edges"][0]

        for name, text in (("duplicate", V1), ("other", V2)):
            response = client.post(f"/api/v1/documents/{name}/versions", json={
                "operation_id": name, "expected_version": None, "content": text,
                "source": {"title": name, "uri": None}, "depends_on": [],
            })
            assert response.status_code == 201, response.text
        ready(client)
        assert len(builds) == 2

        def must_not_open(*args, **kwargs):
            pytest.fail("Graph read opened the model runtime or started an index build")

        monkeypatch.setattr("services.knowledge_service.indexing.loader.open_hipporag_index", must_not_open)
        monkeypatch.setattr(app.state.indexer, "build_index", must_not_open)
        current = client.get(graph)
        assert current.headers["x-tracerag-knowledge-mode"] == "hipporag"
        assert current.status_code == 200
        latest = current.json()
        assert latest["mode"] == "fabric" and latest["ledger_revision"] == 3
        assert len(latest["edges"]) == 2 and not latest["truncated"]
        assert client.get(graph, params={"as_of_revision": r1}).json() == first
        one = client.get(graph, params={"limit": 1}).json()
        assert one["edges"] == latest["edges"][:1] and one["truncated"]
        assert {node["node_id"] for node in one["nodes"]} == {
            one["edges"][0]["source_node_id"], one["edges"][0]["target_node_id"],
        }
        filtered = client.get(graph, params={"doc_id": "duplicate", "limit": 500}).json()
        edge, = filtered["edges"]
        assert edge["edge_id"] == first_edge["edge_id"] and not filtered["truncated"]
        assert {ref["key"]["doc_id"] for ref in edge["evidence_refs"]} == {"course-notice", "duplicate"}
        for ref in edge["evidence_refs"]:
            result = client.post("/api/v1/citations/verify", json={"ref": ref, "ledger_revision": 3})
            assert result.status_code == 200 and result.json()["verdict"] == "verified"

        raw = tmp_path / "documents" / sha256(V1.encode()).hexdigest()
        raw.write_bytes(b"tampered bytes")
        assert client.get(graph, params={"doc_id": "duplicate"}).json()["edges"] == []
        assert len(client.get(graph).json()["edges"]) == 1
        raw.unlink()
        assert client.get(graph, params={"doc_id": "duplicate"}).status_code == 503


@pytest.mark.parametrize("damage", ("map", "fact", "manifest", "missing"))
def test_graph_returns_dependency_error_for_corrupt_artifacts(hybrid, tmp_path, damage):
    make_app, builds = hybrid
    app = make_app()
    with TestClient(app) as client:
        publish(client, 1, V1)
        ready(client)
        directory = view_dir(tmp_path, app.state.config, 1, V1)
        if damage == "map":
            (directory / "source_map.json").write_text("invalid json", encoding="utf-8")
        elif damage == "fact":
            path = directory / "fact_sources.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["facts"][0]["sources"][0]["start_byte"] = 1
            path.write_text(json.dumps(payload), encoding="utf-8")
        elif damage == "manifest":
            path = directory / "manifest.json"
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload["index_id"] = "wrong-view"
            path.write_text(json.dumps(payload), encoding="utf-8")
        else:
            (directory / "fact_sources.json").unlink()
        for _ in range(2):
            result = client.get("/api/v1/knowledge-graph")
            assert result.status_code == 503 and result.json()["code"] == "DEPENDENCY_UNAVAILABLE"
        assert len(builds) == 1
