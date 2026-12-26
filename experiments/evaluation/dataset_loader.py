"""Validate legacy samples and F dataset v1; reconstruct views without future data."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

DOC_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
OP_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def positive(value):
    return type(value) is int and 1 <= value <= 9007199254740991


def version_key(value):
    if not isinstance(value, dict) or not DOC_ID.fullmatch(value.get("doc_id", "")) or not positive(value.get("version")):
        raise ValueError("Invalid version key")
    return value["doc_id"], value["version"]


def load_cases(path: Path) -> list[dict]:
    cases, seen = [], set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        case = json.loads(line)
        required = {"case_id", "question", "as_of_revision", "expected_status", "gold_answers", "gold_versions"}
        if not required <= case.keys():
            raise ValueError("Missing case fields")
        name = case["case_id"]
        if not isinstance(name, str) or not 1 <= len(name) <= 128 or name in seen:
            raise ValueError("Invalid or duplicate case_id")
        seen.add(name)
        if not isinstance(case["question"], str) or not 1 <= len(case["question"].strip()) <= 4000:
            raise ValueError(f"{name}: invalid question")
        revision = case["as_of_revision"]
        if revision is not None and not (type(revision) is int and 0 <= revision <= 9007199254740991):
            raise ValueError(f"{name}: invalid revision")
        answers, versions = case["gold_answers"], case["gold_versions"]
        if not isinstance(answers, list) or any(not isinstance(a, str) or not a.strip() for a in answers):
            raise ValueError(f"{name}: invalid answers")
        if not isinstance(versions, list):
            raise ValueError(f"{name}: invalid gold versions")
        keys = [version_key(v) for v in versions]
        if len(set(keys)) != len(keys):
            raise ValueError(f"{name}: duplicate gold versions")
        status = case["expected_status"]
        if status not in ("answered", "insufficient_evidence"):
            raise ValueError(f"{name}: invalid status")
        if (status == "answered" and (not answers or not versions)) or (status == "insufficient_evidence" and (answers or versions)):
            raise ValueError(f"{name}: status and gold labels disagree")
        if "group" in case and (not isinstance(case["group"], str) or not case["group"]):
            raise ValueError(f"{name}: invalid group")
        cases.append(case)
    if not cases:
        raise ValueError("Empty QA file")
    return cases


@dataclass
class Dataset:
    directory: Path
    events: list[dict]
    cases: list[dict]
    metadata: dict
    fingerprint: str

    def revision(self, case):
        return len(self.events) if case["as_of_revision"] is None else case["as_of_revision"]

    def documents(self, revision: int, view="active") -> list[dict]:
        if type(revision) is not int or not 0 <= revision <= len(self.events):
            raise ValueError("Revision outside dataset")
        if view not in ("active", "history"):
            raise ValueError("Unknown view")
        active, appeared = {}, []
        for number, event in enumerate(self.events[:revision], 1):
            doc_id, payload = event["doc_id"], event["payload"]
            if event["kind"] == "revoke":
                active.pop(doc_id, None)
            else:
                item = {"doc_id": doc_id, "version": (payload["expected_version"] or 0) + 1,
                        "content": payload["content"], "source": payload["source"],
                        "published_revision": number}
                appeared.append(item)
                active[doc_id] = item
        return appeared if view == "history" else sorted(active.values(), key=lambda d: d["doc_id"])


def load_dataset(directory: Path) -> Dataset:
    directory = Path(directory)
    event_path = directory / "events.jsonl"
    if event_path.exists():
        raw = event_path.read_bytes()
        events = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    else:
        raw = (directory / "documents.json").read_bytes()
        legacy = json.loads(raw)
        events = [dict(event, doc_id=legacy["doc_id"]) for event in legacy["operations"]]
    qa_bytes = (directory / "qa.jsonl").read_bytes()
    cases = load_cases(directory / "qa.jsonl")
    metadata_path = directory / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8")) if metadata_path.exists() else {"synthetic": True, "version": "legacy-samples"}
    if not events:
        raise ValueError("Empty events")
    latest, active, known, operations = {}, {}, set(), set()
    for number, event in enumerate(events, 1):
        if not DOC_ID.fullmatch(event.get("doc_id", "")):
            raise ValueError(f"Event {number}: invalid doc_id")
        doc_id, kind, p = event["doc_id"], event["kind"], event["payload"]
        op = p.get("operation_id", "")
        if not OP_ID.fullmatch(op) or op in operations:
            raise ValueError(f"Event {number}: invalid or duplicate operation_id")
        operations.add(op)
        if kind in ("publish", "update"):
            previous = latest.get(doc_id)
            if p.get("expected_version") is not None and not positive(p["expected_version"]):
                raise ValueError(f"Event {number}: invalid previous version")
            if p.get("expected_version") != previous or (kind == "publish") != (previous is None):
                raise ValueError(f"Event {number}: incorrect previous version/kind")
            if not isinstance(p.get("content"), str) or not p["content"] or len(p["content"]) > 1000000:
                raise ValueError(f"Event {number}: invalid content")
            source = p.get("source", {})
            if not isinstance(source.get("title"), str) or not source["title"] or "uri" not in source:
                raise ValueError(f"Event {number}: invalid source")
            if source["uri"] is not None and not isinstance(source["uri"], str):
                raise ValueError(f"Event {number}: invalid URI")
            deps = [version_key(d) for d in p.get("depends_on", [])]
            if len(set(deps)) != len(deps) or any(d not in known for d in deps):
                raise ValueError(f"Event {number}: unknown/duplicate dependency")
            version = (previous or 0) + 1
            latest[doc_id] = active[doc_id] = version
            known.add((doc_id, version))
        elif kind == "revoke":
            if not positive(event.get("version")) or active.get(doc_id) != event["version"] or not isinstance(p.get("reason"), str) or not p["reason"]:
                raise ValueError(f"Event {number}: invalid revocation")
            del active[doc_id]
        else:
            raise ValueError(f"Event {number}: invalid event kind")
    dataset = Dataset(directory, events, cases, metadata, hashlib.sha256(raw + b"\n" + qa_bytes).hexdigest())
    for case in cases:
        revision = dataset.revision(case)
        valid = {(d["doc_id"], d["version"]) for d in dataset.documents(revision)}
        if not {version_key(v) for v in case["gold_versions"]} <= valid:
            raise ValueError(f"{case['case_id']}: gold version inactive, unknown or from future")
    return dataset


def describe(dataset):
    from collections import Counter
    return {"dataset_sha256": dataset.fingerprint, "metadata": dataset.metadata,
            "documents": len({e["doc_id"] for e in dataset.events}), "events": len(dataset.events),
            "qa": len(dataset.cases), "groups": dict(Counter(c.get("group", "legacy") for c in dataset.cases)),
            "statuses": dict(Counter(c["expected_status"] for c in dataset.cases))}
