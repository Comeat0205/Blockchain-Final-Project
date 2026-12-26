"""F-only annotations, isolated from original QA; require explicit human confirmation."""
import json
from pathlib import Path
from .dataset_loader import version_key


def load_supplement(path, dataset):
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("dataset_sha256") != dataset.fingerprint:
        raise ValueError("Supplement dataset fingerprint mismatch")
    known = {c["case_id"]: c for c in dataset.cases}
    annotations = payload.get("cases", {})
    if not isinstance(annotations, dict) or not set(annotations) <= known.keys():
        raise ValueError("Supplement has unknown cases")
    for case_id, annotation in annotations.items():
        if type(annotation.get("human_confirmed")) is not bool or annotation.get("kind") not in ("single", "independent", "multi_hop"):
            raise ValueError("Invalid supplement status or kind")
        if annotation["human_confirmed"] and (not annotation.get("reviewed_by") or not annotation.get("reviewed_at")):
            raise ValueError("Confirmed supplementary labels require reviewer and time")
        sets = annotation.get("sufficient_sets")
        if not isinstance(sets, list) or not sets or any(not isinstance(s, list) or not s for s in sets):
            raise ValueError("Empty sufficient evidence sets")
        case = known[case_id]
        active = {(v["doc_id"], v["version"]) for v in dataset.documents(dataset.revision(case))}
        gold = {version_key(v) for v in case["gold_versions"]}
        if case["expected_status"] != "answered":
            raise ValueError("Evidence sufficiency applies to answerable cases only")
        for group in sets:
            keys = [version_key(v) for v in group]
            if len(set(keys)) != len(keys) or not set(keys) <= (active & gold):
                raise ValueError("Invalid or inactive sufficient evidence")
        normalized = [frozenset(version_key(v) for v in group) for group in sets]
        if any(a <= b for i,a in enumerate(normalized) for j,b in enumerate(normalized) if i != j):
            raise ValueError("Duplicate or non-minimal sufficient sets")
        if annotation["kind"] == "multi_hop" and any(len(s)<2 for s in sets):
            raise ValueError("Multi-hop sets require multiple evidence versions")
    return payload
