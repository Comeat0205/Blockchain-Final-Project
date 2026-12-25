"""Wire and workflow tests with simulated HTTP replies, no Fabric transactions."""

import json
import os
import unittest
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from apps.backend.errors import ApiError
from apps.backend.fabric_app import create_fabric_app
from apps.backend.gateway_client import FabricLedgerGateway
from apps.backend.mock_ledger import MockLedgerGateway
from apps.backend.tests.fabric_smoke import exercise
from contracts.models import Source, VersionKey


_TOKEN = "test-only-gateway-token"
_TITLE = "中文联调公告"
_PUBLISH = {
    "operation_id": "op-1", "expected_version": None,
    "content_hash": "a" * 64, "source": Source(_TITLE, None), "depends_on": (),
}


class SimulatedWire:
    """Represent D's wire contract with fake transaction IDs for fixtures only."""

    def __init__(self):
        self.ledger = MockLedgerGateway()
        self.lose_first_reply = False
        self.requests = []

    @staticmethod
    def _event(event: dict) -> dict:
        event["tx_id"] = f"{event['revision']:064x}"
        record = event["record"]
        record["publication_tx_id"] = f"{record['published_revision']:064x}"
        return event

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.headers.get("authorization") != f"Bearer {_TOKEN}":
            return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "Invalid Bearer."})
        parts = request.url.path.split("/")
        assert parts[1:3] == ["internal", "v1"]
        data = json.loads(request.content) if request.content else {}
        try:
            if parts[3:] == ["versions", "resolve"]:
                assert request.method == "POST" and "as_of_revision" in data
                snapshot = self.ledger.resolve(as_of_revision=data["as_of_revision"])
                body = asdict(snapshot)
                body["mode"] = "fabric"
                for record in body["records"]:
                    record["publication_tx_id"] = f"{record['published_revision']:064x}"
                return httpx.Response(200, json=body)
            doc_id = parts[4]
            if parts[5:] == ["history"]:
                assert request.method == "GET" and not request.content
                history = self.ledger.history(doc_id)
                return httpx.Response(
                    200, json={"mode": "fabric", "events": [self._event(asdict(e)) for e in history.events]},
                )
            if parts[5:] == ["versions"]:
                assert request.method == "POST" and "content" not in data
                source = Source(**data.pop("source"))
                dependencies = tuple(VersionKey(**key) for key in data.pop("depends_on"))
                result = self.ledger.publish(doc_id, source=source, depends_on=dependencies, **data)
                if self.lose_first_reply:
                    self.lose_first_reply = False
                    raise httpx.ReadTimeout("simulated loss after commit")
                # D sends UTF-8 JSON; the client must not rely on a charset header.
                return httpx.Response(
                    201, content=json.dumps(
                        {"mode": "fabric", "event": self._event(asdict(result.event))}, ensure_ascii=False,
                    ).encode("utf-8"), headers={"Content-Type": "application/json"},
                )
            assert request.method == "POST" and parts[5] == "versions" and parts[7] == "revoke"
            result = self.ledger.revoke(VersionKey(doc_id, int(parts[6])), **data)
            return httpx.Response(200, json={"mode": "fabric", "event": self._event(asdict(result.event))})
        except ApiError as exc:
            return httpx.Response(exc.status, json={"code": exc.code, "message": exc.message})


class GatewayClientTests(unittest.TestCase):
    def gateway(self, handler) -> FabricLedgerGateway:
        gateway = FabricLedgerGateway(
            "http://127.0.0.1:8081", _TOKEN, transport=httpx.MockTransport(handler),
        )
        self.addCleanup(gateway.close)
        return gateway

    def test_mixed_backend_workflow_with_simulated_http(self):
        wire = SimulatedWire()
        with TemporaryDirectory() as path, patch.dict(os.environ, {
            "TRACERAG_GATEWAY_URL": "http://127.0.0.1:8081",
            "TRACERAG_GATEWAY_TOKEN": _TOKEN,
            "TRACERAG_RUNTIME_DIR": path,
        }):
            app = create_fabric_app(transport=httpx.MockTransport(wire))
            with TestClient(app) as client:
                self.assertEqual(exercise(client, app.state.ledger, Path(path)), (1, 2, 3))

    def test_read_timeout_after_commit_replays_identical_request(self):
        wire = SimulatedWire()
        wire.lose_first_reply = True
        gateway = self.gateway(wire)
        result = gateway.publish("notice", **_PUBLISH)
        self.assertEqual(result.event.record.source.title, _TITLE)
        self.assertEqual(result.event.revision, 1)
        self.assertEqual(len(wire.requests), 2)
        self.assertEqual(wire.requests[0].content, wire.requests[1].content)
        self.assertEqual(json.loads(wire.requests[0].content)["operation_id"], "op-1")
        self.assertEqual(len(gateway.history("notice").events), 1)

    def test_gateway_unknown_then_auth_failure_still_returns_unknown(self):
        replies = iter((
            httpx.Response(503, json={"code": "COMMIT_UNKNOWN", "message": "private upstream detail"}),
            httpx.Response(401),
        ))
        gateway = self.gateway(lambda request: next(replies))
        with self.assertRaises(ApiError) as result:
            gateway.publish("notice", **_PUBLISH)
        self.assertEqual((result.exception.status, result.exception.code), (503, "COMMIT_UNKNOWN"))
        self.assertNotIn("private", str(result.exception))

    def test_auth_and_preflight_timeout_are_dependency_failures_without_retry(self):
        for issue in ("auth", "connect", "pool"):
            with self.subTest(issue=issue):
                calls = []

                def handler(request):
                    calls.append(request)
                    if issue == "connect":
                        raise httpx.ConnectTimeout("private detail")
                    if issue == "pool":
                        raise httpx.PoolTimeout("private detail")
                    return httpx.Response(401, json={"code": "UNAUTHORIZED", "message": "private detail"})

                with self.assertRaises(ApiError) as result:
                    self.gateway(handler).publish("notice", **_PUBLISH)
                self.assertEqual((result.exception.status, result.exception.code), (503, "DEPENDENCY_UNAVAILABLE"))
                self.assertEqual(len(calls), 1)
                self.assertNotIn("private", str(result.exception))

    def test_read_failures_and_unknown_writes_are_distinct(self):
        calls = []

        def fail(request):
            calls.append(request)
            raise httpx.ReadTimeout("private detail")

        gateway = self.gateway(fail)
        with self.assertRaises(ApiError) as read:
            gateway.resolve(as_of_revision=None)
        self.assertEqual(read.exception.code, "DEPENDENCY_UNAVAILABLE")
        self.assertEqual(len(calls), 1)
        with self.assertRaises(ApiError) as write:
            gateway.publish("notice", **_PUBLISH)
        self.assertEqual(write.exception.code, "COMMIT_UNKNOWN")
        self.assertEqual(len(calls), 3)

    def test_mock_malformed_or_mismatched_write_receipts_never_count_as_success(self):
        for issue in ("mock mode", "missing tx id", "wrong hash", "invalid UTF-8", "empty success"):
            with self.subTest(issue=issue):
                wire = SimulatedWire()

                def broken_reply(request):
                    response = wire(request)
                    if issue == "invalid UTF-8":
                        return httpx.Response(201, content=b"\xff")
                    if issue == "empty success":
                        return httpx.Response(201)
                    data = response.json()
                    if issue == "mock mode":
                        data["mode"] = "mock"
                    if issue == "missing tx id":
                        data["event"]["tx_id"] = None
                    if issue == "wrong hash":
                        data["event"]["record"]["content_hash"] = "b" * 64
                    return httpx.Response(201, json=data)

                with self.assertRaises(ApiError) as result:
                    self.gateway(broken_reply).publish("notice", **_PUBLISH)
                self.assertEqual((result.exception.status, result.exception.code), (503, "COMMIT_UNKNOWN"))
                self.assertEqual(len(wire.requests), 2)

    def test_wrong_revision_or_fake_mode_rejected_for_reads(self):
        for mode, revision in (("fabric", 2), ("mock", 1)):
            with self.subTest(mode=mode, revision=revision):
                gateway = self.gateway(lambda request: httpx.Response(
                    200, json={"mode": mode, "ledger_revision": revision, "records": []},
                ))
                with self.assertRaises(ApiError) as result:
                    gateway.resolve(as_of_revision=1)
                self.assertEqual(result.exception.code, "DEPENDENCY_UNAVAILABLE")

    def test_rejects_gateway_settings_that_would_expose_token(self):
        for url, token in (
            ("http://gateway.example.com", _TOKEN),
            ("https://user:secret@gateway.example.com", _TOKEN),
            ("http://127.0.0.1:8081", "bad\ntoken"),
        ):
            with self.subTest(url=url.split("@")[-1]):
                with self.assertRaises(ValueError) as result:
                    FabricLedgerGateway(url, token)
                self.assertNotIn("secret", str(result.exception))
