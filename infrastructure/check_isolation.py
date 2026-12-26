"""Exercise two running local Fabric backends without invoking model APIs."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
PROFILES = {"demo": 8000, "eval": 8002}


def api(profile, path, payload=None, *, status=200):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = Request(
        f"http://127.0.0.1:{PROFILES[profile]}/api/v1{path}", data,
        headers={"Content-Type": "application/json"} if data is not None else {},
    )
    with urlopen(request, timeout=45) as response:
        assert response.status == status, (profile, path, response.status)
        return json.load(response)


def original(profile, digest):
    return ROOT / "runtime" / profile / "documents" / digest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo-port", type=int, default=PROFILES["demo"])
    parser.add_argument("--eval-port", type=int, default=PROFILES["eval"])
    options = parser.parse_args()
    if options.demo_port == options.eval_port or not all(1 <= port <= 65535 for port in (
        options.demo_port, options.eval_port,
    )):
        parser.error("Demo and Eval require different valid local ports")
    PROFILES.update(demo=options.demo_port, eval=options.eval_port)
    doc_id = f"isolation-{uuid4().hex[:16]}"
    doc_path = f"/documents/{doc_id}/versions"
    written = {}
    start = {}
    try:
        for profile in PROFILES:
            assert api(profile, "/health") == {"status": "ready", "mode": "fabric"}
            start[profile] = api(profile, "/documents")
            assert start[profile]["mode"] == "fabric"

        for profile, other in (("demo", "eval"), ("eval", "demo")):
            before_other = api(other, "/documents")
            content = f"TraceRAG {profile} 隔离测试 {doc_id}。"
            expected_hash = sha256(content.encode("utf-8")).hexdigest()
            payload = {
                "operation_id": doc_id,
                "expected_version": None,
                "content": content,
                "source": {"title": "隔离验收", "uri": None},
                "depends_on": [],
            }
            write = api(profile, doc_path, payload, status=201)
            written[profile] = write["event"]
            event = written[profile]
            current = api(profile, "/documents")
            assert write["mode"] == current["mode"] == "fabric" and event["tx_id"]
            assert current["ledger_revision"] == event["revision"] == start[profile]["ledger_revision"] + 1
            record, = (item for item in current["items"] if item["key"]["doc_id"] == doc_id)
            assert record == event["record"] and record["content_hash"] == expected_hash
            assert original(profile, expected_hash).read_bytes() == content.encode("utf-8")
            assert not original(other, expected_hash).exists()
            assert api(other, "/documents") == before_other
            print(f"{profile}: committed R{event['revision']}, isolated document bytes and unchanged {other} view.")

        assert written["demo"]["tx_id"] != written["eval"]["tx_id"]
    finally:
        for profile in written:
            revoked = api(profile, doc_path + "/1/revoke", {
                "operation_id": f"{doc_id}-revoke", "reason": "隔离验收清理",
            })
            cleaned = api(profile, "/documents")
            assert revoked["event"]["revision"] == cleaned["ledger_revision"]
            assert cleaned["items"] == start[profile]["items"]
            print(f"{profile}: revoked test document at R{cleaned['ledger_revision']}.")
    print("Two Fabric backends passed bidirectional isolation checks without model calls.")


if __name__ == "__main__":
    main()
