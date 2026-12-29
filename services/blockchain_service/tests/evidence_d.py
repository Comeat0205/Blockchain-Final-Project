"""Exercise A's real Fabric adapter and verify the same citation after file changes."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient

from apps.backend.fabric_app import create_fabric_app
from apps.backend.tests.fabric_smoke import exercise
from .integration_d import check_network


def evidence():
    check_network()
    verify_original()


def verify_original():
    with TemporaryDirectory() as directory, patch.dict(os.environ, {"TRACERAG_RUNTIME_DIR": directory}):
        app = create_fabric_app()
        with TestClient(app) as client:
            ledger = app.state.ledger
            first, updated, revoked = exercise(client, ledger, Path(directory))
            record = ledger.resolve(as_of_revision=first).records[0]
            file = Path(directory) / "documents" / record.content_hash
            original = file.read_bytes()
            query = {"question": "课程实验在哪一天提交？", "as_of_revision": first}
            result = client.post("/api/v1/query", json=query)
            result.raise_for_status()
            ref = result.json()["citations"][0]["ref"]

            def verify(revision, verdict):
                response = client.post("/api/v1/citations/verify",
                                       json={"ref": ref, "ledger_revision": revision})
                response.raise_for_status()
                assert response.json()["verdict"] == verdict, response.text

            verify(first, "verified")
            verify(updated, "rejected")
            verify(revoked, "rejected")
            try:
                file.write_bytes(original + b"!")
                verify(first, "rejected")
                assert client.post("/api/v1/query", json=query).json()["status"] == "insufficient_evidence"
                file.unlink()
                missing = client.post("/api/v1/query", json=query)
                assert (missing.status_code, missing.json()["code"]) == (503, "DEPENDENCY_UNAVAILABLE")
            finally:
                file.write_bytes(original)
            verify(first, "verified")
            assert ledger.resolve(as_of_revision=None).ledger_revision == revoked
            print("PASS historical proof, modified/missing/restored original", first, updated, revoked)
            for event in ledger.history(record.key.doc_id).events:
                print(event.kind, event.tx_id)


if __name__ == "__main__":
    evidence()
