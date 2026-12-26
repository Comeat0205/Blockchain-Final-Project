"""Small, repeatable HTTP benchmark. Run serially on the integration network."""
from concurrent.futures import ThreadPoolExecutor
import json
from math import ceil
from statistics import median
from time import perf_counter
from uuid import uuid4

import httpx

from .integration_d import TOKEN, URL, check_network, publish, revoke


def summarize(values):
    return {"n": len(values), "median_ms": round(median(values), 2),
            "p95_ms": round(sorted(values)[ceil(.95 * len(values)) - 1], 2)}


def benchmark(client):
    samples = {}
    docs = [uuid4().hex for _ in range(6)]

    def call(path, body=None):
        start = perf_counter()
        if body is None:
            response = client.get(path)
        else:
            response = client.post(path, json=body)
        elapsed = (perf_counter() - start) * 1000
        response.raise_for_status()
        data = response.json()
        assert data["mode"] == "fabric"
        return data, elapsed

    def measure(label, path, body=None):
        data, elapsed = call(path, body)
        samples.setdefault(label, []).append(elapsed)
        return data

    def view():
        return call("versions/resolve", {"as_of_revision": None})[0]

    initial = view()
    assert not initial["records"]
    base = initial["ledger_revision"]
    for i, doc in enumerate(docs):
        for label, args in [("publish", publish(doc)), ("update", publish(doc, version=1)),
                            ("revoke", revoke(doc, 2))]:
            event = measure(label, *args)["event"]
            assert event["kind"] == label and event["tx_id"]
        if i in (0, 5):
            revision = base + (i + 1) * 3
            for _ in range(12):
                v = measure(f"snapshot_R{revision}", "versions/resolve", {"as_of_revision": revision})
                assert v["ledger_revision"] == revision and not v["records"]
                h = measure(f"history_R{revision}", f"documents/{docs[0]}/history")
                assert len(h["events"]) == 3

    # Six independent publications on two workers, including gateway retries.
    jobs = [uuid4().hex for _ in range(6)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        start = perf_counter()
        responses = list(pool.map(lambda doc: client.post(**payload(doc)), jobs))
        duration = perf_counter() - start
    accepted = []
    for doc, response in zip(jobs, responses):
        data = response.json()
        if response.status_code == 201:
            assert data["mode"] == "fabric" and data["event"]["tx_id"]
            accepted.append(doc)
        else:
            assert (response.status_code, data["code"]) == (409, "VERSION_CONFLICT"), data
    current = view()
    assert [r["key"]["doc_id"] for r in current["records"]] == sorted(accepted)
    assert current["ledger_revision"] == base + 18 + len(accepted)
    for doc in accepted:
        call(*revoke(doc))
    final = view()
    assert not final["records"] and final["ledger_revision"] == base + 18 + 2 * len(accepted)
    return {"start_revision": base, "end_revision": final["ledger_revision"],
            "latency": {label: summarize(v) for label, v in samples.items()},
            "concurrent": {"workers": 2, "requests": len(jobs), "committed": len(accepted),
                           "seconds": round(duration, 3), "tps": round(len(accepted) / duration, 3)}}


def payload(doc):
    path, body = publish(doc)
    return {"url": path, "json": body}


if __name__ == "__main__":
    check_network()
    with httpx.Client(base_url=URL + "/internal/v1/", timeout=60, trust_env=False,
                      headers={"Authorization": "Bearer " + TOKEN}) as client:
        print(json.dumps(benchmark(client), indent=2))
