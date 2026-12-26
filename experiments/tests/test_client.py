import copy
import json
from pathlib import Path
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from experiments.evaluation.api_client import ApiClient, ApiError, TracePredictor, replay, namespaced_event
from experiments.evaluation.dataset_loader import load_dataset

ROOT = Path(__file__).resolve().parents[2]


class FakeWire:
    """Protocol-only test double. Never represents Fabric or real model quality."""
    def __init__(self, start=15):
        self.revision, self.events, self.operations = start, [], {}
        self.calls, self.failures = [], []

    def __call__(self, method, url, payload, timeout):
        self.calls.append((method, url, copy.deepcopy(payload)))
        if self.failures:
            item = self.failures.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if url.endswith("/health"):
            return 200, {}, {"status":"ready","mode":"mock"}
        if url.endswith("/documents"):
            return 200, {}, {"mode":"mock", "ledger_revision":self.revision, "items":[]}
        if url.endswith("/history"):
            doc = url.split("/")[-2]
            return 200, {}, {"events":[e for e in self.events if e["record"]["key"]["doc_id"] == doc]}
        if url.endswith("/citations/verify"):
            return 200, {}, {"mode":"mock","ledger_revision":payload["ledger_revision"],
                             "ref":payload["ref"],"verdict":"mock","reason":None}
        if url.endswith("/query"):
            revision = payload["as_of_revision"]
            relevant = [e for e in self.events if e["revision"] <= revision]
            last = relevant[-1] if relevant else None
            active = last is not None and last["kind"] != "revoke"
            citations = [{"ref":{"key":last["record"]["key"], "chunk_id":"fixture"},"text":"fixture"}] if active else []
            return 200, {"x-tracerag-retrieval-mode":"mock", "x-tracerag-generation-mode":"mock"}, {
                "mode":"mock", "ledger_revision":revision, "status":"answered" if active else "insufficient_evidence",
                "answer": ("周五" if last["record"]["key"]["version"] == 1 else "周日") if active else None,
                "citations":citations}
        op = payload["operation_id"]
        if op in self.operations:
            return 201, {}, self.operations[op]
        parts = url.split("/")
        revoke = url.endswith("/revoke")
        doc_id = parts[-4] if revoke else parts[-2]
        version = int(parts[-2]) if revoke else (payload["expected_version"] or 0) + 1
        kind = "revoke" if revoke else ("publish" if version == 1 else "update")
        self.revision += 1
        event = {"kind":kind,"revision":self.revision,"record":{"key":{"doc_id":doc_id,"version":version}},"tx_id":None}
        self.events.append(event)
        body = {"mode":"mock","event":event}
        self.operations[op] = body
        return 201, {}, body


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset(ROOT / "datasets/samples")
        self.wire = FakeWire()
        self.client = ApiClient("http://localhost:8000", request=self.wire, sleep=lambda _:None, max_polls=2)

    def test_revision_map_nonzero_and_correct_predictions(self):
        saved = []
        mapping = replay(self.dataset, self.client, "test", lambda v:saved.append(copy.deepcopy(v)))
        self.assertEqual(mapping["logical_to_actual"], {"0":15,"1":16,"2":17,"3":18})
        self.assertTrue(saved[-1]["complete"])
        predictor = TracePredictor(self.client, mapping, require_real=False)
        self.assertEqual([predictor.predict(c)["answer"] for c in self.dataset.cases], ["周五","周日",None])
        self.assertEqual(predictor.predict(self.dataset.cases[0])["cited_versions"], [{"doc_id":"course-notice","version":1}])

    def test_real_mode_guard(self):
        mapping = replay(self.dataset, self.client, "test", lambda _:None)
        with self.assertRaisesRegex(ApiError, "NOT_FULL_REAL_MODE"):
            TracePredictor(self.client, mapping).predict(self.dataset.cases[0])

    def test_list_documents_public_contract(self):
        self.assertEqual(self.client.list_documents()["ledger_revision"], 15)

    def test_commit_unknown_retry_preserves_operation(self):
        self.wire.failures = [(503, {}, {"code":"COMMIT_UNKNOWN"})]
        _, attempts = self.client.write(namespaced_event(self.dataset.events[0], "test"))
        self.assertEqual(len(attempts), 2)
        self.assertEqual(self.wire.calls[0][2], self.wire.calls[1][2])

    def test_version_conflict_not_retried(self):
        self.wire.failures = [(409, {}, {"code":"VERSION_CONFLICT"})]
        with self.assertRaises(ApiError):
            self.client.write(self.dataset.events[0])
        self.assertEqual(len(self.wire.calls), 1)

    def test_index_polling_bounded(self):
        self.wire.failures = [(503, {}, {"code":"DEPENDENCY_UNAVAILABLE","message":"Index view is building."})]*3
        with self.assertRaises(ApiError):
            self.client.query("question", 15, 5)
        self.assertEqual(len(self.wire.calls), 3)

    def test_model_failure_never_polled(self):
        self.wire.failures = [(503, {}, {"code":"DEPENDENCY_UNAVAILABLE","message":"Model unavailable."})]
        with self.assertRaises(ApiError):
            self.client.query("question", 15, 5)
        self.assertEqual(len(self.wire.calls), 1)

    def test_wrong_revision_rejected(self):
        self.wire.failures = [(200, {}, {"status":"answered","ledger_revision":999})]
        with self.assertRaisesRegex(ApiError, "INVALID_QUERY_REVISION_OR_STATUS"):
            self.client.query("question", 15, 5)

    def test_foreign_citation_rejected(self):
        mapping = replay(self.dataset, self.client, "test", lambda _:None)
        self.wire.events[0]["record"]["key"]["doc_id"] = "foreign"
        with self.assertRaisesRegex(ApiError, "FOREIGN_CITATION"):
            TracePredictor(self.client, mapping, require_real=False).predict(self.dataset.cases[0])

    def test_interleaved_write_stops_after_persisting_receipt(self):
        saved = []
        def save(state):
            saved.append(copy.deepcopy(state))
            if len(saved) == 1:
                self.wire.revision += 1
        with self.assertRaisesRegex(ValueError, "Non-contiguous"):
            replay(self.dataset, self.client, "test", save)
        self.assertEqual(len(saved[-1]["events"]), 2)
        self.assertFalse(saved[-1]["complete"])

    def test_namespace_does_not_mutate_inputs(self):
        original = copy.deepcopy(self.dataset.events[0])
        updated = namespaced_event(original, "run1")
        self.assertNotEqual(updated["doc_id"], original["doc_id"])
        self.assertEqual(original, self.dataset.events[0])

    def test_base_url_rejects_credentials_and_api_path(self):
        for url in ("http://user:secret@localhost", "http://localhost/api/v1", "http://localhost?key=secret"):
            with self.assertRaises(ValueError):
                ApiClient(url)

    def test_actual_http_transport_roundtrip_with_explicit_fake_server(self):
        wire = self.wire
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.respond(None)
            def do_POST(self):
                self.respond(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            def respond(self, payload):
                status, headers, body = wire(self.command, self.path, payload, 1)
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                for key,value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(json.dumps(body, ensure_ascii=False).encode("utf-8"))
            def log_message(self, *args):
                pass
        with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                client = ApiClient(f"http://127.0.0.1:{server.server_port}")
                self.assertEqual(client.health()["body"]["mode"], "mock")
                mapping = replay(self.dataset, client, "http", lambda _:None)
                self.assertEqual(TracePredictor(client,mapping,require_real=False).predict(self.dataset.cases[1])["answer"], "周日")
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
