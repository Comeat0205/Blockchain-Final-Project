"""Opt-in real Fabric tests for network/multi only."""
import argparse
import hashlib
import json
import os
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median

import httpx

NETWORK = Path(__file__).resolve().parents[1] / "network/multi"
PROJECT = "tracerag-d-multi"
COMPOSE = ["docker", "compose", "-p", PROJECT, "-f", str(NETWORK / "compose.yaml")]
CLIENT = httpx.Client(timeout=58, trust_env=False)
TOKENS = {i: os.environ[f"TRACE_ORG{i}_TOKEN"] for i in range(1, 4)}
RUN = uuid.uuid4().hex[:10]


def call(org, path, body=None, joint="", token=None):
    headers = {"Authorization": "Bearer " + (token or TOKENS[org])}
    if joint:
        headers["X-Trace-Endorsers"] = joint
    url = f"http://127.0.0.1:1808{org}/internal/v1/{path}"
    return CLIENT.request("GET" if body is None else "POST", url, headers=headers, json=body)


def write(org, doc, prev=None, joint="", revoke=False, op=None):
    path = f"documents/{doc}/versions"
    body = {"operation_id": op or uuid.uuid4().hex}
    if revoke:
        body["reason"] = "withdraw"
        path += f"/{prev}/revoke"
    else:
        body.update(expected_version=prev, content_hash=hashlib.sha256(body["operation_id"].encode()).hexdigest(),
                    source={"title": doc, "uri": None}, depends_on=[])
    return call(org, path, body, joint)


def view(org=1, at=None):
    r = call(org, "versions/resolve", {"as_of_revision": at})
    r.raise_for_status()
    assert r.json()["mode"] == "fabric"
    return r.json()


def report(case, r, expected):
    data = r.json()
    print(case, r.status_code, data.get("code", data.get("event", {}).get("tx_id")), flush=True)
    assert r.status_code == expected, (case, r.text)
    return data


def wait_for(check, timeout=90):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            if check():
                return round(time.monotonic() - start, 3)
        except httpx.HTTPError:
            pass
        time.sleep(.5)
    raise TimeoutError("Network did not recover")


def consistent():
    head = view()
    wait_for(lambda: head == view(2) == view(3))
    print("Three identical views at", head["ledger_revision"], flush=True)
    return head


def permissions():
    doc = "joint-" + RUN
    op = "first-" + RUN
    report("wrong credential", call(2, "versions/resolve", {"as_of_revision": None}, token=TOKENS[1]), 401)
    result = report("joint create", write(1, doc, joint="Org2MSP,Org1MSP", op=op), 201)
    head = consistent()
    p = call(3, f"documents/{doc}/policy").json()
    assert p == {"owner_msp": "Org1MSP", "required_endorsers": ["Org1MSP", "Org2MSP"]}, p
    assert write(1, doc, joint="Org1MSP,Org2MSP", op=op).json() == result
    report("cross-org replay", write(2, doc, joint="Org1MSP,Org2MSP", op=op), 403)
    report("unauthorized update", write(2, doc, 1), 403)
    report("unauthorized revoke", write(3, doc, 1, revoke=True), 403)
    assert view() == head
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda _: write(1, doc, 1), range(2)))
    assert sorted(r.status_code for r in outcomes) == [201, 409], [r.text for r in outcomes]
    report("owner revoke", write(1, doc, 2, revoke=True), 200)
    # Different gateways contend on the same global revision, without a shared queue.
    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(lambda org: write(org, f"{doc}-{org}"), (2, 3)))
    for org, reply in zip((2, 3), replies):
        report(f"parallel Org{org}", reply, 201)
    consistent()
    for org in (2, 3):
        report("solo revoke", write(org, f"{doc}-{org}", 1, revoke=True), 200)
    assert consistent()["ledger_revision"] == head["ledger_revision"] + 6
    for peer in (1, 2, 3):
        assert view(peer, head["ledger_revision"]) == head
        history = call(peer, f"documents/{doc}/history").json()["events"]
        assert [e["kind"] for e in history] == ["publish", "update", "revoke"]
        assert history[0] == result["event"]


def control(action, *services):
    subprocess.run([*COMPOSE, action, *services], check=True, timeout=90)


def faults():
    peer = "peer0.org2.example.com"
    doc = "protected-" + RUN
    group = "Org1MSP,Org2MSP,Org3MSP"
    report("three-party creation", write(1, doc, joint=group), 201)
    before = consistent()
    try:
        control("stop", peer)
        report("missing required peer on first publication", write(1, doc+"b", joint=group), 503)
        report("missing required peer on update", write(1, doc, 1), 503)
        assert view() == before
        report("independent publication", write(3, doc+"c"), 201)
    finally:
        start = time.monotonic()
        control("start", peer)
        wait_for(lambda: view(1) == view(2) == view(3))
        print("peer catch-up seconds", round(time.monotonic()-start, 3))
    # Ledger catch-up can precede rediscovery by the endorsing gateway.
    def joint_ready():
        reply = write(1, doc, 1, revoke=True, op="joint-recovery-" + RUN)
        if reply.status_code == 503:
            return False
        report("joint revoke", reply, 200)
        return True
    wait_for(joint_ready)
    print("peer recovery through joint commit seconds", round(time.monotonic()-start, 3))
    report("independent revoke", write(3, doc+"c", 1, revoke=True), 200)
    one, two = "orderer1.example.com", "orderer2.example.com"
    op = "recover-" + RUN
    consistent()
    try:
        control("stop", one)
        start = time.monotonic()
        def after_election():
            r = write(1, doc+"d", op="elect-" + RUN)
            if r.status_code == 503:
                print("during election", r.json()["code"], flush=True)
                return False
            report("one orderer down", r, 201)
            return True
        wait_for(after_election)
        print("election to confirmation seconds", round(time.monotonic()-start, 3))
        pinned = consistent()
        control("stop", two)
        report("lost quorum", write(1, doc+"d", 1, op=op), 503)
        assert view() == pinned
    finally:
        start = time.monotonic()
        control("start", one, two)
    # An orderer may have accepted the proposal before the quorum was lost.
    # Reconcile the SAME operation even if it commits during leader election.
    def recovered():
        response = write(1, doc+"d", 1, op=op)
        if response.status_code == 503:
            return False
        report("quorum restored", response, 201)
        return True
    wait_for(recovered)
    print("quorum recovery seconds", round(time.monotonic()-start, 3))
    assert consistent()["ledger_revision"] == pinned["ledger_revision"] + 1
    assert len(call(1, f"documents/{doc}d/history").json()["events"]) == 2
    report("cleanup", write(1, doc+"d", 2, revoke=True), 200)
    consistent()


def benchmark():
    for workers in (1, 2, 4, 8):
        docs = [f"bench-{RUN}-{workers}-{n}" for n in range(8)]
        start = time.monotonic()
        with ThreadPoolExecutor(workers) as pool:
            replies = list(pool.map(lambda d: write(1, d), docs))
        seconds = time.monotonic() - start
        ok = [d for d, r in zip(docs, replies) if r.status_code == 201]
        assert len(ok) == len(docs), [r.text for r in replies if r.status_code != 201]
        print("workers", workers, "committed", len(ok), "tps", round(len(ok)/seconds, 3), flush=True)
        for doc in ok:
            assert write(1, doc, 1, revoke=True).status_code == 200
        rev = consistent()["ledger_revision"]
        for label, path, body in [("snapshot", "versions/resolve", {"as_of_revision": rev}),
                                  ("history", f"documents/{docs[0]}/history", None)]:
            samples = []
            for _ in range(10):
                start = time.monotonic()
                result = call(1, path, body)
                samples.append(1000*(time.monotonic()-start))
                result.raise_for_status()
            print(label, "median ms", round(median(samples), 2), flush=True)


def insufficient():
    before = consistent()
    data = dict(operation_id=RUN, content_hash="a"*64, expected_version=None,
                source={"title": "insufficient", "uri": None}, depends_on=[])
    args = ["publish", "insufficient-" + RUN, "0", json.dumps(data), "Org1MSP,Org2MSP"]
    p = subprocess.run([*COMPOSE, "run", "--rm", "tools", "bash", "/config/network.sh",
                        "single-endorser", json.dumps({"Args": args})],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
    print(p.stdout)
    assert p.returncode and "ENDORSEMENT_POLICY_FAILURE" in p.stdout
    assert consistent() == before


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("scenario", choices=["permissions", "faults", "benchmark", "insufficient", "evidence"])
    args = parser.parse_args()
    if not __debug__ or os.environ.get("COMPOSE_PROJECT_NAME") != PROJECT:
        raise RuntimeError("Run network/multi/start.ps1 in the same shell first")
    for org in TOKENS:
        port = subprocess.check_output([*COMPOSE, "port", f"gateway{org}", "8081"], text=True)
        assert port.strip() == f"127.0.0.1:1808{org}"
    print("Run", RUN, args.scenario, flush=True)
    if args.scenario == "insufficient":
        insufficient()
    elif args.scenario == "evidence":
        os.environ.update(TRACERAG_GATEWAY_TOKEN=TOKENS[1],
                          TRACERAG_GATEWAY_URL="http://127.0.0.1:18081")
        from .evidence_d import verify_original
        assert not consistent()["records"]
        verify_original()
        consistent()
    elif args.scenario == "permissions":
        permissions()
    elif args.scenario == "faults":
        faults()
    else:
        benchmark()


if __name__ == "__main__":
    main()
