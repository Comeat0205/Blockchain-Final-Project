import json
import unittest
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator

from apps.backend.app import create_app
from apps.backend.mock_ledger import MockLedgerGateway
from contracts.models import HippoRagConfig, KnowledgeIndexer, RetrievalService


ROOT = Path(__file__).resolve().parents[3]
SAMPLE = json.loads((ROOT / "datasets/samples/documents.json").read_text(encoding="utf-8"))
SCHEMAS = json.loads((ROOT / "contracts/schemas.json").read_text(encoding="utf-8"))
DOC_ID = SAMPLE["doc_id"]
DOCUMENTS = "/api/v1/documents"
PUBLISH = f"{DOCUMENTS}/{DOC_ID}/versions"
HISTORY = f"{DOCUMENTS}/{DOC_ID}/history"
PUBLISH_PAYLOAD = SAMPLE["operations"][0]["payload"]
UPDATE_PAYLOAD = SAMPLE["operations"][1]["payload"]
CHINESE_DOCUMENT_SHA256 = "48d35c2d28bcf82f7ef5a194cd79046099441e96fb9301481bed16aad57fe88c"


class PhaseOneApiTests(unittest.TestCase):
    def setUp(self):
        self.resources = ExitStack()
        self.addCleanup(self.resources.close)
        self.runtime_dir = Path(self.resources.enter_context(TemporaryDirectory()))
        self.ledger = MockLedgerGateway()
        self.indexer = Mock(spec_set=KnowledgeIndexer)
        self.retrieval = Mock(spec_set=RetrievalService)
        self.client = self.make_client()

    def make_client(self, mode="mock"):
        app = create_app(
            indexer=self.indexer,
            retrieval=self.retrieval,
            ledger=self.ledger,
            config=HippoRagConfig("test-revision", "utf8-v1", "test-llm", "test-embedding"),
            runtime_dir=self.runtime_dir,
            mode=mode,
        )
        return self.resources.enter_context(TestClient(app))

    def assert_schema(self, response, name):
        Draft202012Validator(
            {**SCHEMAS, "$ref": "#/$defs/" + name},
            format_checker=Draft202012Validator.FORMAT_CHECKER,
        ).validate(response.json())

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status, response.text)
        self.assert_schema(response, "Error")
        self.assertEqual(response.json()["code"], code)

    def test_health_and_openapi_show_public_routes(self):
        health = self.client.get("/api/v1/health")
        self.assertEqual(health.status_code, 200)
        self.assert_schema(health, "HealthResponse")
        self.assertEqual(health.json(), {"status": "ready", "mode": "mock"})
        routes = self.client.get("/openapi.json").json()["paths"]
        self.assertEqual(
            set(routes),
            {
                "/api/v1/health",
                "/api/v1/documents",
                "/api/v1/knowledge-graph",
                "/api/v1/documents/{doc_id}/versions",
                "/api/v1/documents/{doc_id}/history",
                "/api/v1/documents/{doc_id}/versions/{version}/revoke",
                "/api/v1/query",
                "/api/v1/citations/verify",
            },
        )
        self.assertEqual(self.client.get("/schemas.json").json(), SCHEMAS)

    def test_chinese_publication_stores_original_bytes_and_returns_mock_history(self):
        publication = self.client.post(PUBLISH, json=PUBLISH_PAYLOAD)
        self.assertEqual(publication.status_code, 201, publication.text)
        self.assert_schema(publication, "WriteResponse")
        result = publication.json()
        self.assertEqual(result["mode"], "mock")
        event = result["event"]
        self.assertEqual(event["kind"], "publish")
        self.assertEqual(event["revision"], 1)
        self.assertEqual(event["record"]["key"], {"doc_id": DOC_ID, "version": 1})
        self.assertIsNone(event["tx_id"])
        self.assertIsNone(event["record"]["publication_tx_id"])
        self.assertEqual(event["record"]["content_hash"], CHINESE_DOCUMENT_SHA256)
        path = self.runtime_dir / "documents" / CHINESE_DOCUMENT_SHA256
        self.assertEqual(path.read_bytes(), PUBLISH_PAYLOAD["content"].encode("utf-8"))
        self.assertEqual(len(path.read_bytes()), 36)

        history = self.client.get(HISTORY)
        self.assertEqual(history.status_code, 200)
        self.assert_schema(history, "HistoryResponse")
        self.assertEqual(history.json(), {"mode": "mock", "events": [event]})
        self.assertEqual(self.indexer.mock_calls, [])
        self.assertEqual(self.retrieval.mock_calls, [])

    def test_retry_returns_original_event_even_after_later_update(self):
        first = self.client.post(PUBLISH, json=PUBLISH_PAYLOAD)
        duplicate = self.client.post(PUBLISH, json=PUBLISH_PAYLOAD)
        updated = self.client.post(PUBLISH, json=UPDATE_PAYLOAD)
        retried = self.client.post(PUBLISH, json=PUBLISH_PAYLOAD)
        for result in (first, duplicate, updated, retried):
            self.assertEqual(result.status_code, 201, result.text)
        self.assertEqual(first.json(), duplicate.json())
        self.assertEqual(first.json(), retried.json())
        updated_event = updated.json()["event"]
        self.assertEqual(updated_event["kind"], "update")
        self.assertEqual(updated_event["record"]["previous_version"], 1)
        history = self.client.get(HISTORY).json()["events"]
        self.assertEqual(history, [first.json()["event"], updated_event])
        self.assertEqual([item["revision"] for item in history], [1, 2])
        self.assertEqual(len(list((self.runtime_dir / "documents").iterdir())), 2)

    def test_operation_id_conflict_is_global(self):
        self.assertEqual(self.client.post(PUBLISH, json=PUBLISH_PAYLOAD).status_code, 201)
        changed = {**PUBLISH_PAYLOAD, "content": "内容变更"}
        self.assert_error(self.client.post(PUBLISH, json=changed), 409, "OPERATION_CONFLICT")
        self.assert_error(
            self.client.post(f"{DOCUMENTS}/another-document/versions", json=PUBLISH_PAYLOAD),
            409,
            "OPERATION_CONFLICT",
        )
        self.assertEqual(len(self.client.get(HISTORY).json()["events"]), 1)

    def test_version_conflict_does_not_advance_revision(self):
        self.assertEqual(self.client.post(PUBLISH, json=PUBLISH_PAYLOAD).status_code, 201)
        conflict = {**UPDATE_PAYLOAD, "expected_version": 2}
        self.assert_error(self.client.post(PUBLISH, json=conflict), 409, "VERSION_CONFLICT")
        updated = self.client.post(PUBLISH, json=UPDATE_PAYLOAD)
        self.assertEqual(updated.status_code, 201)
        self.assertEqual(updated.json()["event"]["revision"], 2)
        self.assertEqual(updated.json()["event"]["record"]["key"]["version"], 2)

    def test_missing_document_or_dependency_returns_not_found(self):
        self.assert_error(self.client.get(HISTORY), 404, "NOT_FOUND")
        self.assert_error(self.client.post(PUBLISH, json=UPDATE_PAYLOAD), 404, "NOT_FOUND")
        payload = {**PUBLISH_PAYLOAD, "depends_on": [{"doc_id": "missing", "version": 1}]}
        self.assert_error(self.client.post(PUBLISH, json=payload), 404, "NOT_FOUND")
        self.assertEqual(self.client.post(PUBLISH, json=PUBLISH_PAYLOAD).json()["event"]["revision"], 1)

    def test_reordered_dependencies_are_an_equivalent_request(self):
        dependencies = [{"doc_id": "left", "version": 1}, {"doc_id": "right", "version": 1}]
        for dependency in dependencies:
            key = dependency["doc_id"]
            published = self.client.post(
                f"{DOCUMENTS}/{key}/versions",
                json={**PUBLISH_PAYLOAD, "operation_id": key},
            )
            self.assertEqual(published.status_code, 201)

        first = self.client.post(PUBLISH, json={**PUBLISH_PAYLOAD, "depends_on": dependencies})
        retry = self.client.post(PUBLISH, json={**PUBLISH_PAYLOAD, "depends_on": dependencies[::-1]})
        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(retry.status_code, 201, retry.text)
        self.assertEqual(first.json(), retry.json())
        self.assertEqual(first.json()["event"]["revision"], 3)

    def test_invalid_parameters_return_contract_error_without_saving_bytes(self):
        for changes in (
            {"content": ""},
            {"expected_version": True},
            {"expected_version": 0},
            {"operation_id": "invalid\n"},
            {"unexpected_field": "value"},
            {"source": {"title": "标题", "uri": "invalid uri"}},
            {"source": {"title": "标题\ud800", "uri": None}},
            {"depends_on": [{"doc_id": "invalid\n", "version": 1}]},
            {"depends_on": [{"doc_id": "duplicate", "version": 1}] * 2},
        ):
            with self.subTest(fields=tuple(changes)):
                payload = {**PUBLISH_PAYLOAD, **changes}
                self.assert_error(
                    self.client.post(
                        PUBLISH,
                        content=json.dumps(payload),
                        headers={"Content-Type": "application/json"},
                    ),
                    400,
                    "INVALID_REQUEST",
                )
        self.assert_error(
            self.client.post(f"{DOCUMENTS}/invalid%20id/versions", json=PUBLISH_PAYLOAD),
            400,
            "INVALID_REQUEST",
        )
        self.assert_error(
            self.client.get(f"{DOCUMENTS}/invalid%20id/history"), 400, "INVALID_REQUEST"
        )
        self.assertFalse((self.runtime_dir / "documents").exists())

    def test_invalid_json_utf8_or_media_type_returns_contract_error(self):
        headers = {"Content-Type": "application/json"}
        for payload in (b"{", b"\xff", b"[]", b'{"content":"\\ud800"}'):
            with self.subTest(payload=payload):
                self.assert_error(
                    self.client.post(PUBLISH, content=payload, headers=headers),
                    400,
                    "INVALID_REQUEST",
                )
        surrogate = {**PUBLISH_PAYLOAD, "content": "文本\ud800"}
        self.assert_error(
            self.client.post(PUBLISH, content=json.dumps(surrogate), headers=headers),
            400,
            "INVALID_REQUEST",
        )
        self.assert_error(
            self.client.post(PUBLISH, content=json.dumps(PUBLISH_PAYLOAD)),
            400,
            "INVALID_REQUEST",
        )
        self.assertFalse((self.runtime_dir / "documents").exists())

    def test_mock_receipts_are_never_promoted_to_fabric(self):
        fabric_client = self.make_client(mode="fabric")
        self.assertEqual(self.client.post(PUBLISH, json=PUBLISH_PAYLOAD).status_code, 201)
        self.assert_error(fabric_client.get(HISTORY), 503, "DEPENDENCY_UNAVAILABLE")
        self.assert_error(
            fabric_client.post(PUBLISH, json=PUBLISH_PAYLOAD),
            503,
            "DEPENDENCY_UNAVAILABLE",
        )

    def test_storage_failure_does_not_publish_a_version(self):
        file_path = self.runtime_dir / "documents"
        file_path.write_bytes(b"not a directory")
        self.assert_error(
            self.client.post(PUBLISH, json=PUBLISH_PAYLOAD),
            503,
            "DEPENDENCY_UNAVAILABLE",
        )
        self.assert_error(self.client.get(HISTORY), 404, "NOT_FOUND")
