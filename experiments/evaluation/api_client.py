"""Public HTTP API only. Bounded index polling and idempotent write retries."""
from __future__ import annotations
import copy
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request


class ApiError(RuntimeError):
    def __init__(self, status, code, message="", attempts=None):
        # Do not expose upstream response bodies or request headers in exceptions.
        super().__init__(f"HTTP {status}: {code}")
        self.status, self.code, self.attempts = status, code, attempts or []


def transport(method, url, payload, timeout):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method,
                                     headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        response = urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        response = exc
    except (OSError, urllib.error.URLError) as exc:
        raise ApiError(0, "TRANSPORT_ERROR") from exc
    with response:
        try:
            body = json.loads(response.read().decode("utf-8"))
        except (ValueError, UnicodeError) as exc:
            raise ApiError(response.status, "INVALID_JSON") from exc
        return response.status, {k.lower(): v for k, v in response.headers.items()}, body


class ApiClient:
    def __init__(self, base_url, *, timeout=90, index_timeout=240, max_polls=120,
                 request=transport, sleep=time.sleep, clock=time.monotonic):
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/") or parsed.query or parsed.fragment or parsed.username:
            raise ValueError("base_url must be an origin without /api/v1, credentials or query")
        if timeout <= 0 or index_timeout <= 0 or max_polls < 0:
            raise ValueError("Timeouts must be positive; max_polls nonnegative")
        self.base_url = base_url.rstrip("/")
        self.timeout, self.index_timeout, self.max_polls = timeout, index_timeout, max_polls
        self.request, self.sleep, self.clock = request, sleep, clock

    def call(self, method, path, payload=None):
        status, headers, body = self.request(method, self.base_url + "/api/v1" + path, payload, self.timeout)
        if not isinstance(body, dict):
            raise ApiError(status, "INVALID_RESPONSE")
        return status, {k.lower(): v for k, v in headers.items()}, body

    def health(self):
        status, headers, body = self.call("GET", "/health")
        if status != 200 or body.get("status") != "ready":
            raise ApiError(status, body.get("code", "NOT_READY"))
        return {"body": body, "headers": {k: v for k, v in headers.items() if k.startswith("x-tracerag-")}}

    def history(self, doc_id):
        status, _, body = self.call("GET", f"/documents/{doc_id}/history")
        if status == 404:
            return []
        if status != 200:
            raise ApiError(status, body.get("code", "HISTORY_ERROR"))
        return body["events"]

    def list_documents(self):
        status, _, body = self.call("GET", "/documents")
        if status != 200 or not isinstance(body.get("items"), list) or type(body.get("ledger_revision")) is not int:
            raise ApiError(status, body.get("code", "INVALID_DOCUMENT_LIST"))
        return body

    def write(self, event):
        suffix = f"/documents/{event['doc_id']}/versions"
        if event["kind"] == "revoke":
            suffix += f"/{event['version']}/revoke"
        attempts = []
        for attempt in range(3):
            started = self.clock()
            try:
                status, _, body = self.call("POST", suffix, event["payload"])
            except ApiError as exc:
                attempts.append({"status": exc.status, "code": exc.code, "seconds": self.clock() - started})
                if exc.code != "TRANSPORT_ERROR" or attempt == 2:
                    exc.attempts = attempts
                    raise
                self.sleep(.5)
                continue
            attempts.append({"status": status, "code": body.get("code"), "seconds": self.clock() - started})
            if status in (200, 201):
                revision = body.get("event", {}).get("revision")
                if type(revision) is not int or revision < 1:
                    raise ApiError(status, "INVALID_WRITE_RECEIPT", attempts=attempts)
                return body, attempts
            if status != 503 or body.get("code") != "COMMIT_UNKNOWN" or attempt == 2:
                raise ApiError(status, body.get("code", "WRITE_ERROR"), attempts=attempts)
            self.sleep(.5)
        raise AssertionError("Unreachable")

    def query(self, question, revision, top_k):
        payload = {"question": question, "as_of_revision": revision, "top_k": top_k}
        start, attempts = self.clock(), []
        for poll in range(self.max_polls + 1):
            before = self.clock()
            status, headers, body = self.call("POST", "/query", payload)
            elapsed = self.clock() - before
            attempts.append({"status": status, "code": body.get("code"), "seconds": elapsed})
            if status == 200:
                if body.get("status") not in ("answered", "insufficient_evidence") or body.get("ledger_revision") != revision:
                    raise ApiError(200, "INVALID_QUERY_REVISION_OR_STATUS", attempts=attempts)
                return body, headers, {"query_seconds": elapsed, "total_seconds": self.clock() - start,
                    "index_wait_seconds": max(0, self.clock() - start - elapsed), "attempts": attempts}
            ready_later = status == 503 and body.get("code") == "DEPENDENCY_UNAVAILABLE" and body.get("message") in (
                "Index view is not ready.", "Index view is building.")
            if not ready_later or poll == self.max_polls or self.clock() - start >= self.index_timeout:
                raise ApiError(status, body.get("code", "QUERY_ERROR"), attempts=attempts)
            self.sleep(min(2, max(0, self.index_timeout - (self.clock() - start))))
        raise AssertionError("Unreachable")

    def verify(self, ref, revision):
        status, _, body = self.call("POST", "/citations/verify", {"ref": ref, "ledger_revision": revision})
        if status != 200 or body.get("verdict") not in ("verified", "rejected", "mock"):
            raise ApiError(status, body.get("code", "INVALID_VERIFICATION"))
        if set(body) != {"mode", "ledger_revision", "ref", "verdict", "reason"}:
            raise ApiError(200, "VERIFICATION_SCHEMA_MISMATCH")
        if type(body["ledger_revision"]) is not int or body["ledger_revision"] != revision:
            raise ApiError(200, "VERIFICATION_REVISION_MISMATCH")
        # Compare complete ref, including byte range and hashes, without bool/int coercion.
        if json.dumps(body["ref"], sort_keys=True) != json.dumps(ref, sort_keys=True):
            raise ApiError(200, "VERIFICATION_REF_MISMATCH")
        mode, verdict, reason = body["mode"], body["verdict"], body["reason"]
        valid = ((mode == "mock" and verdict == "mock" and reason is None) or
                 (mode == "fabric" and verdict == "verified" and reason is None) or
                 (mode == "fabric" and verdict == "rejected" and reason in
                  ("not_selected", "invalid_reference", "content_mismatch")))
        if not valid:
            raise ApiError(200, "VERIFICATION_MODE_OR_VERDICT_MISMATCH")
        return body


def namespaced_event(event, namespace):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,24}", namespace):
        raise ValueError("Namespace must be 1-24 ASCII identifier characters")
    result = copy.deepcopy(event)
    result["doc_id"] = namespace + "-" + result["doc_id"]
    if len(result["doc_id"]) > 64:
        raise ValueError("Namespaced doc_id too long")
    p = result["payload"]
    p["operation_id"] = namespace + "-" + p["operation_id"]
    if len(p["operation_id"]) > 128:
        raise ValueError("Namespaced operation_id too long")
    for dep in p.get("depends_on", []):
        dep["doc_id"] = namespace + "-" + dep["doc_id"]
    return result


def replay(dataset, client, namespace, save):
    """Persist every receipt immediately; stop on interleaved writes or conflicts."""
    state = {"namespace": namespace, "dataset_sha256": dataset.fingerprint,
             "logical_to_actual": {}, "events": [], "complete": False}
    for number, event in enumerate(dataset.events, 1):
        actual_event = namespaced_event(event, namespace)
        response, attempts = client.write(actual_event)
        receipt = response["event"]
        revision = receipt["revision"]
        entry = {"logical_revision": number, "actual_revision": revision,
                 "receipt": response, "attempts": attempts}
        state["events"].append(entry)
        state["logical_to_actual"][str(number)] = revision
        if number == 1:
            state["logical_to_actual"]["0"] = revision - 1
        save(state)
        expected_version = event.get("version") if event["kind"] == "revoke" else (event["payload"]["expected_version"] or 0) + 1
        if receipt.get("kind") != event["kind"] or receipt.get("record", {}).get("key") != {"doc_id": actual_event["doc_id"], "version": expected_version}:
            raise ValueError("Receipt does not match requested event")
        if number > 1 and revision != state["logical_to_actual"][str(number - 1)] + 1:
            raise ValueError("Non-contiguous revisions: external write or inconsistent replay; stop")
    state["complete"] = True
    save(state)
    return state


class TracePredictor:
    def __init__(self, client, revision_map, top_k=5, require_real=True):
        self.client, self.mapping, self.top_k, self.require_real = client, revision_map, top_k, require_real

    def predict(self, case):
        logical = case["as_of_revision"]
        if logical is None:
            logical = max(map(int, self.mapping["logical_to_actual"]))
        revision = self.mapping["logical_to_actual"][str(logical)]
        result, headers, timing = self.client.query(case["question"], revision, self.top_k)
        modes = {"ledger": result.get("mode"), "retrieval": headers.get("x-tracerag-retrieval-mode"),
                 "generation": headers.get("x-tracerag-generation-mode")}
        if self.require_real and modes != {"ledger": "fabric", "retrieval": "hipporag", "generation": "bailian"}:
            raise ApiError(200, "NOT_FULL_REAL_MODE")
        citations = result.get("citations", [])
        prefix = self.mapping["namespace"] + "-"
        versions, verifications = [], []
        for citation in citations:
            key = dict(citation["ref"]["key"])
            if not key["doc_id"].startswith(prefix):
                raise ApiError(200, "FOREIGN_CITATION")
            key["doc_id"] = key["doc_id"][len(prefix):]
            versions.append(key)
            try:
                verified = self.client.verify(citation["ref"], result["ledger_revision"])
                if verified["mode"] != result["mode"]:
                    raise ApiError(200, "VERIFICATION_QUERY_MODE_MISMATCH")
                verifications.append(dict(verified, protocol_validated=True))
            except ApiError as exc:
                verifications.append({"verdict": "ERROR", "code": exc.code,
                    "error_category": "protocol" if exc.status == 200 else "http_or_transport"})
        return {"status": result["status"], "answer": result.get("answer"), "cited_versions": versions,
                "citations_available": True, "verifications": verifications, "raw": result,
                "modes": modes, "actual_revision": revision, **timing}
