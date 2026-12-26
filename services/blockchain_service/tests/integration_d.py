"""Opt-in checks on the dedicated Compose network, launched from repository root."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from apps.backend.errors import ApiError
from apps.backend.gateway_client import FabricLedgerGateway
from .fabric_test import TOKEN, request

PROJECT = "tracerag-d-integration"
FILE = Path(__file__).resolve().parents[1] / "network" / "compose.yaml"
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", str(FILE)]
URL = "http://127.0.0.1:8081"


def check_network():
    if os.environ.get("COMPOSE_PROJECT_NAME") != PROJECT or os.getenv("TRACERAG_GATEWAY_URL", URL) != URL:
        raise RuntimeError("Requires the local tracerag-d-integration project")
    port = subprocess.check_output([*COMPOSE, "port", "gateway", "8081"], text=True)
    if port.strip() != "127.0.0.1:8081":
        raise RuntimeError("Unexpected gateway port")
    if not __debug__:
        raise RuntimeError("Do not disable assertions")


def snapshot(at=None):
    status, data = request("versions/resolve", {"as_of_revision": at})
    assert status == 200, data
    return data


def publish(doc, deps=(), version=None):
    return (f"documents/{doc}/versions",
            dict(operation_id=uuid4().hex, expected_version=version, depends_on=list(deps),
                 source={"title": "中文联调公告", "uri": None},
                 content_hash=sha256(f"{doc}/{version}".encode()).hexdigest()))


def revoke(doc, version=1):
    return (f"documents/{doc}/versions/{version}/revoke",
            dict(operation_id=uuid4().hex, reason="测试撤销"))


def dependencies():
    prefix = uuid4().hex[:12]
    a, b, c = [prefix + x for x in "abc"]
    before = snapshot()
    assert not before["records"]
    with ThreadPoolExecutor(2) as pool:
        writes = list(pool.map(lambda doc: request(*publish(doc)), [b, a]))
    assert sorted(status for status, _ in writes) == [201, 201], writes
    keys = [{"doc_id": doc, "version": 1} for doc in [a, b]]
    path, body = publish(c, reversed(keys))
    saved = request(path, body)
    assert saved[0] == 201 and saved[1]["event"]["record"]["depends_on"] == keys
    assert request(path, dict(body, depends_on=keys)) == saved
    pinned = snapshot()
    assert pinned["ledger_revision"] == before["ledger_revision"] + 3
    assert [r["key"]["doc_id"] for r in pinned["records"]] == [a, b, c]
    assert request(*publish(a, version=1))[0] == 201
    assert request(*revoke(b))[0] == 200
    current = snapshot()
    assert [r["key"] for r in current["records"]] == [
        {"doc_id": a, "version": 2}, {"doc_id": c, "version": 1}]
    assert current["records"][1]["depends_on"] == keys
    assert snapshot(pinned["ledger_revision"]) == pinned
    assert request(*revoke(a, 2))[0] == request(*revoke(c))[0] == 200
    end = snapshot()
    assert not end["records"] and end["ledger_revision"] == before["ledger_revision"] + 7
    status, error = request("versions/resolve", {"as_of_revision": end["ledger_revision"] + 1})
    assert (status, error["code"]) == (400, "INVALID_REQUEST")
    print("PASS dependencies, concurrency, document views", end, flush=True)


def restore(service, before):
    subprocess.run([*COMPOSE, "start", service], check=True)
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            view = snapshot()
        except (OSError, AssertionError):
            time.sleep(1)
            continue
        assert view == before, view
        return
    raise RuntimeError(f"{service} did not recover")


def faults():
    before = snapshot()
    assert not before["records"]
    for service in ["gateway", "peer0.org1.example.com", "orderer.example.com"]:
        doc = "retry-" + uuid4().hex
        original = publish(doc)
        try:
            subprocess.run([*COMPOSE, "stop", service], check=True)
            if service == "gateway":
                client = FabricLedgerGateway(URL, TOKEN)
                try:
                    client.resolve(as_of_revision=None)
                except ApiError as e:
                    assert (e.status, e.code) == (503, "DEPENDENCY_UNAVAILABLE")
                    print(service, e.status, e.code, flush=True)
                else:
                    raise AssertionError("Backend accepted offline gateway")
                finally:
                    client.close()
            elif service.startswith("peer"):
                status, data = request("versions/resolve", {"as_of_revision": None})
                assert (status, data["code"]) == (503, "DEPENDENCY_UNAVAILABLE"), data
                print(service, status, data["code"], flush=True)
            else:
                status, data = request(*original)
                print(service, status, data, flush=True)
                assert (status, data["code"]) == (503, "COMMIT_UNKNOWN"), data
        finally:
            restore(service, before)
    deadline = time.monotonic() + 90
    while True:
        status, result = request(*original)
        if status == 201:
            break
        assert status == 503 and time.monotonic() < deadline, result
        time.sleep(2)
    assert request(*original) == (201, result)
    assert snapshot()["ledger_revision"] == before["ledger_revision"] + 1
    assert request(f"documents/{doc}/history")[1]["events"] == [result["event"]]
    assert request(*revoke(doc))[0] == 200
    assert not snapshot()["records"]
    print("PASS recovery, one publication", result["event"]["tx_id"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--faults", action="store_true", help="Stop and restart isolated test services")
    args = parser.parse_args()
    check_network()
    dependencies()
    if args.faults:
        faults()
