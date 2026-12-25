"""Run only against the local D test network. Creates a unique test document."""
import concurrent.futures
import json
import os
from pathlib import Path
import unittest
import urllib.error
import urllib.request
import uuid

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[3]
SCHEMA = json.loads((ROOT / "contracts/schemas.json").read_text(encoding="utf8"))
FIXTURES = json.loads(Path(__file__).with_name("snapshots.json").read_text(encoding="utf8"))
TOKEN = os.environ["TRACERAG_GATEWAY_TOKEN"]
BASE = "http://127.0.0.1:8081/internal/v1/"


def request(path, body=None, token=TOKEN):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(BASE + path, data, {
        "Content-Type": "application/json", "Authorization": "Bearer " + token})
    try:
        response = urllib.request.urlopen(req, timeout=60)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        result = json.load(response)
        schema = ("Error" if response.status >= 400 else
                  "HistoryResponse" if path.endswith("history") else
                  "LedgerSnapshot" if path.endswith("resolve") else "WriteResponse")
        Draft202012Validator({"$defs": SCHEMA["$defs"], "$ref": "#/$defs/" + schema}).validate(result)
        if response.status < 400 and result["mode"] != "fabric":
            raise AssertionError("Expected real Fabric")
        return response.status, result


class Fabric(unittest.TestCase):
    def check(self, path, body, status=200, code=None):
        actual, result = request(path, body)
        self.assertEqual(actual, status, result)
        if code:
            self.assertEqual(result["code"], code)
        return result

    def snapshot(self, revision=None):
        return self.check("versions/resolve", {"as_of_revision": revision})

    def test_lifecycle(self):
        start = self.snapshot()["ledger_revision"]
        doc = "course-notice" if start == 0 else "notice-" + uuid.uuid4().hex
        prefix = "documents/" + doc + "/"
        publish = prefix + "versions"
        revoke = publish + "/2/revoke"
        history = prefix + "history"
        self.assertEqual(request(history, token="invalid")[0], 401)
        self.check(history, None, 404, "NOT_FOUND")
        self.check("versions/resolve", {"as_of_revision": start+1}, 400, "INVALID_REQUEST")
        first, second = [v["records"][0] for v in FIXTURES["snapshots"][1:3]]
        body = dict(operation_id=doc, expected_version=None, content_hash=first["content_hash"],
                    source=first["source"], depends_on=[])
        key = dict(doc_id=doc, version=1)
        self.check(publish, dict(body, depends_on=[key]), 404, "NOT_FOUND")
        self.check(publish, dict(body, depends_on=[key, key]), 400, "INVALID_REQUEST")
        a = self.check(publish, body, 201)
        self.assertEqual(self.check(publish, body, 201), a)
        self.check(publish, dict(body, content_hash="a"*64), 409, "OPERATION_CONFLICT")
        update = dict(body, expected_version=1, content_hash=second["content_hash"])
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda suffix: request(publish, dict(update, operation_id=doc+suffix)), ["x","y"]))
        self.assertEqual(sorted(s for s, _ in results), [201, 409], results)
        self.assertEqual(dict(results)[409]["code"], "VERSION_CONFLICT")
        b = dict(results)[201]
        reason = dict(operation_id=doc+"z", reason="withdrawn")
        self.check(publish + "/1/revoke", reason, 409, "VERSION_CONFLICT")
        c = self.check(revoke, reason)
        self.assertEqual(self.check(revoke, reason), c)
        self.check(revoke, dict(reason, operation_id=doc+"again"), 409, "VERSION_CONFLICT")
        events = self.check(history, None)["events"]
        self.assertEqual(events, [item["event"] for item in (a,b,c)])
        self.assertEqual([e["kind"] for e in events], ["publish","update","revoke"])
        self.assertEqual([e["revision"] for e in events], [start+i for i in (1,2,3)])
        self.assertEqual(c["event"]["record"], b["event"]["record"])
        for event in events:
            self.assertRegex(event["tx_id"], r"^[a-f0-9]{64}$")
            print(doc, event["revision"], event["kind"], event["tx_id"])
        self.assertEqual(self.snapshot()["ledger_revision"], start+3)
        for i in (0,1,2,3):
            view = self.snapshot(start+i)
            self.assertEqual(view["ledger_revision"], start+i)
            records = [x for x in view["records"] if x["key"]["doc_id"] == doc]
            expected = [] if i in (0,3) else [events[i-1]["record"]]
            self.assertEqual(records, expected)
            if records:
                self.assertEqual(records[0]["publication_tx_id"], events[i-1]["tx_id"])
        new = dict(body, operation_id=doc+"next", expected_version=2, depends_on=[key])
        d = self.check(publish,new,201)["event"]
        self.assertEqual(d["record"]["key"]["version"],3)
        self.assertEqual(d["record"]["previous_version"],2)
        self.assertEqual(d["record"]["depends_on"],[key])
        self.check(publish+"/3/revoke",dict(reason, operation_id=doc+"end"))
        self.assertEqual(self.snapshot()["ledger_revision"],start+5)


if __name__ == "__main__":
    unittest.main()
