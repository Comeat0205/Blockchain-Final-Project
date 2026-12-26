"""Contract, fixture and Python port consistency checks."""

import hashlib
import inspect
import json
import re
import unittest
from dataclasses import fields
from pathlib import Path
from typing import get_args

from jsonschema import Draft202012Validator, ValidationError

from contracts import models
from services.knowledge_service.indexing import api as indexing
from services.knowledge_service.retrieval import api as retrieval


ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def content_hash(raw):
    return hashlib.sha256(raw).hexdigest()


class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.definitions = read_json("contracts/schemas.json")
        cls.public_api = read_json("contracts/public.openapi.json")
        cls.gateway_api = read_json("contracts/gateway.openapi.json")
        cls.mock = read_json("apps/frontend/mocks/scenarios.json")
        cls.sample = read_json("datasets/samples/documents.json")

    def assert_schema(self, name, data):
        root = {**self.definitions, "$ref": "#/$defs/" + name}
        Draft202012Validator(
            root, format_checker=Draft202012Validator.FORMAT_CHECKER
        ).validate(data)

    def assert_wire_schema(self, location, data):
        ref = location["content"]["application/json"]["schema"]["$ref"]
        prefix = "./schemas.json#/$defs/"
        self.assertTrue(ref.startswith(prefix), ref)
        self.assert_schema(ref.removeprefix(prefix), data)

    def test_openapi_paths_and_schema_references(self):
        Draft202012Validator.check_schema(self.definitions)
        for spec in (self.public_api, self.gateway_api):
            self.assertEqual(spec["openapi"], "3.1.0")
            operation_ids = set()
            for path, operations in spec["paths"].items():
                for operation in operations.values():
                    operation_id = operation["operationId"]
                    self.assertNotIn(operation_id, operation_ids)
                    operation_ids.add(operation_id)
                    parameters = operation.get("parameters", [])
                    self.assertEqual(
                        set(re.findall(r"\{([^}]+)\}", path)),
                        {item["name"] for item in parameters if item["in"] == "path"},
                    )
                    for parameter in parameters:
                        self.assertEqual(parameter.get("required", False), parameter["in"] == "path")
                        self.assertIn(
                            parameter["schema"]["$ref"].split("/")[-1],
                            self.definitions["$defs"],
                        )
                    locations = list(operation["responses"].values())
                    if "requestBody" in operation:
                        locations.append(operation["requestBody"])
                    for location in locations:
                        ref = location["content"]["application/json"]["schema"]["$ref"]
                        self.assertTrue(ref.startswith("./schemas.json#/$defs/"))
                        self.assertIn(ref.split("/")[-1], self.definitions["$defs"])

    def test_python_ports_match_shared_types(self):
        for implementation, protocol, names in (
            (indexing, models.KnowledgeIndexer, ("parse_document", "build_index", "load_index")),
            (retrieval, models.RetrievalService, ("retrieve_evidence", "generate_answer")),
        ):
            for name in names:
                expected = inspect.signature(getattr(protocol, name))
                expected = expected.replace(parameters=list(expected.parameters.values())[1:])
                self.assertEqual(inspect.signature(getattr(implementation, name)), expected)
        for name in (
            "VersionKey", "Source", "VersionRecord", "VersionEvent", "LedgerSnapshot",
            "EvidenceRef", "WriteResponse", "HistoryResponse",
            "DocumentListResponse", "GraphNode", "GraphEdge", "KnowledgeGraphResponse",
        ):
            self.assertEqual(
                {field.name for field in fields(getattr(models, name))},
                set(self.definitions["$defs"][name]["properties"]),
            )

    def test_internal_error_matches_schema_and_every_public_route(self):
        error_schema = self.definitions["$defs"]["Error"]
        self.assertEqual(
            set(get_args(models.ErrorCode)),
            set(error_schema["properties"]["code"]["enum"]),
        )
        self.assertEqual(
            {field.name for field in fields(models.ErrorResponse)},
            set(error_schema["properties"]),
        )
        response = models.ErrorResponse("INTERNAL_ERROR", "An unexpected server error occurred.")
        payload = {"code": response.code, "message": response.message}
        for operations in self.public_api["paths"].values():
            for operation in operations.values():
                self.assert_wire_schema(operation["responses"]["500"], payload)

    def test_frontend_fixtures_cover_public_api(self):
        expected = set()
        for path, operations in self.public_api["paths"].items():
            path = path.format(doc_id=self.sample["doc_id"], version=2)
            for method, operation in operations.items():
                route = f"{method.upper()} {path}"
                expected.add(route)
                status = next(code for code in operation["responses"] if code.startswith("2"))
                response = self.mock["responses"][route]
                self.assert_wire_schema(operation["responses"][status], response)
                self.assertEqual(response["mode"], "mock")
        self.assertEqual(set(self.mock["responses"]), expected)

    def test_simulated_verification_and_abstention_cannot_claim_success(self):
        query = self.mock["responses"]["POST /api/v1/query"]
        with self.assertRaises(ValidationError):
            self.assert_schema("QueryResponse", {**query, "status": "insufficient_evidence"})
        verify = self.mock["responses"]["POST /api/v1/citations/verify"]
        with self.assertRaises(ValidationError):
            self.assert_schema("VerifyResponse", {**verify, "verdict": "verified"})
        with self.assertRaises(ValidationError):
            self.assert_schema("VerifyResponse", {**verify, "mode": "fabric", "verdict": "rejected"})

    def test_snapshot_read_fixtures_agree_with_sample_history_and_query_refs(self):
        routes = self.mock["responses"]
        alternatives = self.mock["alternatives"]
        history = routes[f"GET /api/v1/documents/{self.sample['doc_id']}/history"]["events"]
        for revision, docs, graph, answer in (
            (1, alternatives["documents_at_revision_1"], alternatives["graph_at_revision_1"],
             alternatives["query_at_revision_1"]),
            (2, routes["GET /api/v1/documents"], routes["GET /api/v1/knowledge-graph"],
             routes["POST /api/v1/query"]),
            (3, alternatives["documents_at_revision_3"], alternatives["graph_at_revision_3"],
             alternatives["query_at_revision_3"]),
        ):
            self.assert_schema("DocumentListResponse", docs)
            self.assert_schema("KnowledgeGraphResponse", graph)
            self.assertEqual(docs["ledger_revision"], revision)
            self.assertEqual(graph["ledger_revision"], revision)
            self.assertEqual(docs["items"], [history[revision - 1]["record"]] if revision < 3 else [])
            self.assertEqual(
                [ref for edge in graph["edges"] for ref in edge["evidence_refs"]],
                [citation["ref"] for citation in answer["citations"]],
            )
            self.assertEqual(
                {node["node_id"] for node in graph["nodes"]},
                {edge[key] for edge in graph["edges"] for key in ("source_node_id", "target_node_id")},
            )

    def test_sample_versions_and_evidence_integrity(self):
        document_id = self.sample["doc_id"]
        root = f"/api/v1/documents/{document_id}"
        history = self.mock["responses"][f"GET {root}/history"]["events"]
        gateway_paths = self.gateway_api["paths"]
        payload_by_version = {}
        self.assertEqual([event["kind"] for event in history], ["publish", "update", "revoke"])
        for index, operation in enumerate(self.sample["operations"], start=1):
            event = history[index - 1]
            self.assertEqual(event["revision"], index)
            self.assertEqual(event["kind"], operation["kind"])
            self.assertIsNone(event["tx_id"])
            self.assertIsNone(event["record"]["publication_tx_id"])
            payload = operation["payload"]
            if operation["kind"] == "revoke":
                self.assert_schema("RevokeRequest", payload)
                self.assertEqual(event["reason"], payload["reason"])
                self.assertEqual(event["record"], history[operation["version"] - 1]["record"])
                continue
            self.assert_schema("PublicPublishRequest", payload)
            raw = payload["content"].encode("utf-8")
            gateway_payload = {key: value for key, value in payload.items() if key != "content"}
            gateway_payload["content_hash"] = content_hash(raw)
            self.assert_wire_schema(
                gateway_paths["/internal/v1/documents/{doc_id}/versions"]["post"]["requestBody"],
                gateway_payload,
            )
            self.assertEqual(event["record"]["content_hash"], content_hash(raw))
            self.assertEqual(event["record"]["key"], {"doc_id": document_id, "version": index})
            self.assertEqual(event["record"]["previous_version"], payload["expected_version"])
            self.assertEqual(event["record"]["source"], payload["source"])
            payload_by_version[index] = raw

        snapshots = read_json("services/blockchain_service/tests/snapshots.json")["snapshots"]
        self.assertEqual([item["ledger_revision"] for item in snapshots], [0, 1, 2, 3])
        expected_records = [[], [history[0]["record"]], [history[1]["record"]], []]
        for item, records in zip(snapshots, expected_records, strict=True):
            self.assert_schema("LedgerSnapshot", item)
            self.assertEqual(item["records"], records)

        answers = [
            self.mock["alternatives"]["query_at_revision_1"],
            self.mock["responses"]["POST /api/v1/query"],
            self.mock["alternatives"]["query_at_revision_3"],
        ]
        cases = (ROOT / "datasets/samples/qa.jsonl").read_text(encoding="utf-8").splitlines()
        for response, line in zip(answers, cases, strict=True):
            case = json.loads(line)
            self.assert_schema("EvaluationCase", case)
            self.assert_schema("QueryRequest", {key: case[key] for key in ("question", "as_of_revision")})
            self.assert_schema("QueryResponse", response)
            self.assertEqual(response["ledger_revision"], case["as_of_revision"])
            self.assertEqual(response["status"], case["expected_status"])
            if response["answer"] is not None:
                self.assertIn(response["answer"], case["gold_answers"])
            self.assertEqual([item["ref"]["key"] for item in response["citations"]], case["gold_versions"])
            for citation in response["citations"]:
                ref = citation["ref"]
                version = ref["key"]["version"]
                raw = payload_by_version[version]
                start, end = ref["start_byte"], ref["end_byte"]
                self.assertLess(start, end)
                chunk = raw[start:end]
                self.assertEqual(ref["chunk_id"], f"{document_id}:v{version}:b{start}-{end}")
                self.assertEqual(chunk.decode("utf-8"), citation["text"])
                self.assertEqual(ref["chunk_hash"], content_hash(chunk))
                self.assertEqual(citation["content_hash"], content_hash(raw))

        verify = self.mock["responses"]["POST /api/v1/citations/verify"]
        self.assert_schema("VerifyRequest", {"ref": verify["ref"], "ledger_revision": verify["ledger_revision"]})
        self.assertEqual(verify["ref"], answers[1]["citations"][0]["ref"])
        self.assertEqual(verify["verdict"], "mock")
