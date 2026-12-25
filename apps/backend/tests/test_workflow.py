import json
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
from starlette.exceptions import HTTPException

from apps.backend.app import create_app
from apps.backend.errors import ApiError
from apps.backend.evidence import EvidenceVerifier, ref_from_json
from apps.backend.mock_knowledge import MockIndexer, MockRetrieval
from apps.backend.mock_ledger import MockLedgerGateway
from apps.backend.storage import DocumentStore
from contracts.models import AnswerDraft, HippoRagConfig, VerifiedEvidence


ROOT = Path(__file__).resolve().parents[3]
SAMPLE = json.loads((ROOT / "datasets/samples/documents.json").read_text(encoding="utf-8"))
SCHEMAS = json.loads((ROOT / "contracts/schemas.json").read_text(encoding="utf-8"))
NOTICE = "/api/v1/documents/course-notice/versions"
QUERY = "/api/v1/query"
VERIFY = "/api/v1/citations/verify"


class ControlledIndexer(MockIndexer):
    def __init__(self):
        self.started = Event()
        self.release = Event()
        self.release.set()
        self.fail = False
        self.build_count = 0

    def build_index(self, documents, config, output_dir):
        self.build_count += 1
        self.started.set()
        if not self.release.wait(timeout=4) or self.fail:
            raise OSError("test index failure")
        return super().build_index(documents, config, output_dir)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.directory = Path(self.stack.enter_context(TemporaryDirectory()))
        self.store = DocumentStore(self.directory / "documents")
        self.ledger = MockLedgerGateway()
        self.indexer = ControlledIndexer()
        self.retrieval = MockRetrieval()
        config = HippoRagConfig("test", "utf8-v1", "llm", "embedding")
        app = create_app(
            indexer=self.indexer, retrieval=self.retrieval, ledger=self.ledger,
            config=config, runtime_dir=self.directory,
        )
        self.client = self.stack.enter_context(TestClient(app, raise_server_exceptions=False))
        self.stack.callback(self.indexer.release.set)

    def assert_schema(self, body, definition):
        Draft202012Validator({**SCHEMAS, "$ref": "#/$defs/" + definition}).validate(body)

    def publish_notice(self, index=0):
        response = self.client.post(NOTICE, json=SAMPLE["operations"][index]["payload"])
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def query(self, revision=None, top_k=5, question="课程实验在哪一天提交？"):
        return self.client.post(
            QUERY, json={"question": question, "top_k": top_k, "as_of_revision": revision},
        )

    def ready(self, **kwargs):
        deadline = monotonic() + 3
        while True:
            response = self.query(**kwargs)
            if response.status_code != 503 or monotonic() >= deadline:
                break
            sleep(0.02)
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assert_schema(body, "QueryResponse")
        self.assertEqual(body["mode"], "mock")
        return body

    def test_publish_update_revoke_and_historical_queries(self):
        self.assertEqual(self.query().json()["status"], "insufficient_evidence")
        self.assertEqual(self.publish_notice()["event"]["revision"], 1)
        r1 = self.ready()
        self.assertEqual((r1["ledger_revision"], r1["answer"]), (1, "周五"))
        self.assertEqual(self.publish_notice(1)["event"]["revision"], 2)
        r2 = self.ready()
        self.assertEqual((r2["ledger_revision"], r2["answer"]), (2, "周日"))
        op = SAMPLE["operations"][2]["payload"]
        response = self.client.post(NOTICE + "/2/revoke", json=op)
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_schema(response.json(), "WriteResponse")
        self.assertEqual(response.json()["event"]["revision"], 3)
        self.assertIsNone(response.json()["event"]["tx_id"])
        self.assertEqual(self.client.post(NOTICE + "/2/revoke", json=op).json(), response.json())
        conflict = self.client.post(NOTICE + "/2/revoke", json={**op, "operation_id": "another-revoke"})
        self.assertEqual((conflict.status_code, conflict.json()["code"]), (409, "VERSION_CONFLICT"))
        self.assertEqual(self.query().json()["status"], "insufficient_evidence")
        self.assertEqual(self.ready(revision=1), r1)
        self.assertEqual(self.ready(revision=2), r2)
        self.assertEqual(self.indexer.build_count, 2)
        ref = r1["citations"][0]["ref"]
        for revision in (1, 2, 3):
            result = self.client.post(VERIFY, json={"ref": ref, "ledger_revision": revision}).json()
            self.assert_schema(result, "VerifyResponse")
            self.assertEqual((result["ledger_revision"], result["verdict"], result["reason"]), (revision, "mock", None))
            checked = EvidenceVerifier(self.store, self.ledger.resolve(as_of_revision=revision)).verify(ref_from_json(ref))
            if revision == 1:
                self.assertIsInstance(checked, VerifiedEvidence)
            else:
                self.assertEqual(checked, "not_selected")
        self.assertEqual(self.query(revision=4).status_code, 400)

    def test_multihop_requires_two_citations(self):
        for doc_id, content in (
            ("owner", "区块链课程由软件学院负责。"),
            ("office", "软件学院办公室位于A楼。"),
        ):
            payload = {**SAMPLE["operations"][0]["payload"], "operation_id": doc_id, "content": content}
            self.assertEqual(self.client.post(f"/api/v1/documents/{doc_id}/versions", json=payload).status_code, 201)
        question = "区块链课程负责学院的办公室在哪里？"
        answer = self.ready(question=question, top_k=2)
        self.assertEqual(answer["answer"], "A楼")
        self.assertEqual({item["ref"]["key"]["doc_id"] for item in answer["citations"]}, {"owner", "office"})
        self.assertEqual(self.query(question=question, top_k=1).json()["status"], "insufficient_evidence")

    def test_tampered_candidate_never_reaches_generation(self):
        self.publish_notice()
        self.ready()
        rank = self.retrieval.retrieve_evidence

        def changed(question, index, *, limit):
            item = rank(question, index, limit=limit)[0]
            return [replace(item, chunk=transform(item.chunk))]

        for transform in (
            lambda chunk: replace(chunk, text="篡改"),
            lambda chunk: replace(chunk, ref=replace(chunk.ref, start_byte=1)),
            lambda chunk: replace(chunk, ref=replace(chunk.ref, chunk_hash="0" * 64)),
        ):
            with (
                patch.object(self.retrieval, "retrieve_evidence", side_effect=changed),
                patch.object(self.retrieval, "generate_answer") as generator,
            ):
                self.assertEqual(self.query().json()["status"], "insufficient_evidence")
                generator.assert_not_called()

    def test_tampered_or_missing_original(self):
        record = self.publish_notice()["event"]["record"]
        self.ready()
        path = self.directory / "documents" / record["content_hash"]
        path.write_bytes(b"tampered")
        with patch.object(self.retrieval, "generate_answer") as generator:
            self.assertEqual(self.query().json()["status"], "insufficient_evidence")
            generator.assert_not_called()
        path.unlink()
        result = self.query()
        self.assertEqual((result.status_code, result.json()["code"]), (503, "DEPENDENCY_UNAVAILABLE"))

    def test_reference_rejects_inconsistent_id_utf8_boundary_and_hash(self):
        self.publish_notice()
        ref = ref_from_json(self.ready()["citations"][0]["ref"])
        verifier = EvidenceVerifier(self.store, self.ledger.resolve(as_of_revision=1))
        self.assertEqual(verifier.verify(replace(ref, chunk_id="wrong")), "invalid_reference")
        inside_character = replace(
            ref, start_byte=1, chunk_id=f"course-notice:v1:b1-{ref.end_byte}",
        )
        self.assertEqual(verifier.verify(inside_character), "invalid_reference")
        self.assertEqual(verifier.verify(replace(ref, chunk_hash="0" * 64)), "content_mismatch")

    def test_rejects_unknown_and_over_budget_citations(self):
        self.publish_notice()
        self.ready()
        for ids in (("unknown",), ("unknown", "another")):
            with patch.object(self.retrieval, "generate_answer", return_value=AnswerDraft("模拟答案", ids)) as generate:
                self.assertEqual(self.query(top_k=1).json()["status"], "insufficient_evidence")
                self.assertEqual(generate.call_args.kwargs["max_citations"], 1)
                self.assertEqual(len(generate.call_args.args[1]), 1)

    def test_index_build_is_single_flight_and_failure_does_not_use_old_view(self):
        self.publish_notice()
        self.ready()
        self.publish_notice(1)
        self.indexer.release.clear()
        self.indexer.started.clear()
        self.indexer.fail = True
        self.assertEqual(self.query().status_code, 503)
        self.assertTrue(self.indexer.started.wait(2))
        self.assertEqual(self.query().status_code, 503)
        self.assertEqual(self.query(revision=1).json()["answer"], "周五")
        self.assertEqual(self.indexer.build_count, 2)
        self.indexer.release.set()
        deadline = monotonic() + 2
        while monotonic() < deadline:
            result = self.query()
            self.assertEqual(result.status_code, 503)
            if "failed" in result.json()["message"]:
                break
            sleep(0.01)
        else:
            self.fail("Index build failure was not reported")
        self.indexer.fail = False
        self.assertEqual(self.ready()["answer"], "周日")

    def test_model_and_ledger_unavailable_and_commit_unknown(self):
        self.publish_notice()
        self.ready()
        for adapter, method in ((self.ledger, "resolve"), (self.retrieval, "generate_answer")):
            with patch.object(adapter, method, side_effect=TimeoutError("sensitive test value")):
                result = self.query()
                self.assertEqual((result.status_code, result.json()["code"]), (503, "DEPENDENCY_UNAVAILABLE"))
                self.assertNotIn("sensitive", result.text)

        publish = self.ledger.publish

        def committed_then_timeout(*args, **kwargs):
            publish(*args, **kwargs)
            raise TimeoutError("response was lost")

        with patch.object(self.ledger, "publish", side_effect=committed_then_timeout):
            response = self.client.post(NOTICE, json=SAMPLE["operations"][1]["payload"])
            self.assertEqual((response.status_code, response.json()["code"]), (503, "COMMIT_UNKNOWN"))
        retry = self.publish_notice(1)
        self.assertEqual(retry["event"]["revision"], 2)
        self.assertEqual(self.ledger.resolve(as_of_revision=None).ledger_revision, 2)

    def test_query_keeps_snapshot_when_generation_updates_ledger(self):
        self.publish_notice()
        self.ready()
        generate = self.retrieval.generate_answer

        def concurrent_update(question, evidence, config, *, max_citations):
            return_value = generate(question, evidence, config, max_citations=max_citations)
            raw_hash = self.store.put("课程实验提交窗口为周日。")
            self.ledger.publish(
                "course-notice", operation_id="during-query", expected_version=1,
                content_hash=raw_hash, source=evidence[0].record.source, depends_on=(),
            )
            return return_value

        with patch.object(self.retrieval, "generate_answer", side_effect=concurrent_update):
            result = self.query().json()
        self.assertEqual((result["ledger_revision"], result["answer"]), (1, "周五"))
        self.assertEqual(result["citations"][0]["ref"]["key"]["version"], 1)
        self.assertEqual(self.ready()["answer"], "周日")

    def test_framework_error_preserves_status_and_allow_header(self):
        response = self.client.get(QUERY)
        self.assertEqual(response.status_code, 405)
        self.assertEqual(response.headers["allow"], "POST")
        self.assert_schema(response.json(), "Error")

    def test_unexpected_error_is_redacted_in_response_and_logs(self):
        with (
            patch.object(self.ledger, "resolve", side_effect=RuntimeError("private-token-test-value")),
            self.assertLogs("apps.backend.app", level="ERROR") as logs,
        ):
            result = self.query()
        self.assertEqual(result.status_code, 500)
        self.assertEqual(
            result.json(),
            {"code": "INTERNAL_ERROR", "message": "An unexpected server error occurred."},
        )
        self.assert_schema(result.json(), "Error")
        self.assertNotIn("private-token-test-value", "\n".join(logs.output))
        self.assertNotIn("Traceback", "\n".join(logs.output))

    def test_explicit_server_errors_do_not_expose_private_details(self):
        for error in (
            ApiError(500, "INTERNAL_ERROR", "private detail"),
            HTTPException(500, "private detail", {"X-Internal-Token": "private"}),
        ):
            with self.subTest(error=type(error)), patch.object(self.ledger, "resolve", side_effect=error):
                result = self.query()
                self.assertEqual(result.status_code, 500)
                self.assertEqual(result.json()["code"], "INTERNAL_ERROR")
                self.assertNotIn("private", result.text)
                self.assertNotIn("x-internal-token", result.headers)
