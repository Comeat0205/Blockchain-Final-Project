"""Explicit denominators; missing measurements are null, never fabricated zeroes."""
from collections import Counter
import math
import re
import unicodedata


def normalize(text):
    text = re.sub(r"\[\d+\]", "", unicodedata.normalize("NFKC", text or "")).lower()
    return "".join(c for c in text if not c.isspace() and not unicodedata.category(c).startswith("P"))


def char_f1(actual, gold):
    a, b = Counter(normalize(actual)), Counter(normalize(gold))
    overlap = sum((a & b).values())
    return 2 * overlap / (sum(a.values()) + sum(b.values())) if a and b else float(a == b)


def keys(items):
    return {(v["doc_id"], v["version"]) for v in items}


def fraction(numerator, denominator):
    return {"value": numerator / denominator if denominator else None,
            "numerator": numerator, "denominator": denominator}


def percentile(values, p):
    return sorted(values)[max(0, math.ceil(len(values) * p) - 1)] if values else None


def summarize(rows):
    counts = Counter()
    latency, prepare, wait = [], [], []
    for row in rows:
        case, pred = row["case"], row["prediction"]
        expected = case["expected_status"]
        status = pred["status"]
        error = status == "ERROR"
        answered = status == "answered"
        counts["cases"] += 1
        counts["errors"] += error
        counts["answers"] += answered
        counts["abstentions"] += status == "insufficient_evidence"
        counts["status_correct"] += not error and status == expected
        if expected == "answered":
            counts["answerable"] += 1
            counts["em"] += answered and any(normalize(pred.get("answer")) == normalize(a) for a in case["gold_answers"])
            counts["f1_sum"] += max((char_f1(pred.get("answer"), a) for a in case["gold_answers"]), default=0) if answered else 0
        else:
            counts["unanswerable"] += 1
            counts["correct_abstentions"] += status == "insufficient_evidence"
        gold = keys(case["gold_versions"])
        # A failed request has no observable citations; retrieval metrics stay unavailable.
        if not error and pred.get("citations_available", True):
            cited = keys(pred.get("cited_versions", []))
            counts["citation_cases"] += 1
            counts["citation_observed_answers"] += answered
            counts["cited"] += len(cited)
            counts["gold_cited"] += len(gold & cited)
            if expected == "answered":
                counts["citation_gold"] += len(gold)
            counts["answers_with_citations"] += answered and bool(cited)
            if "active_versions" in row:
                active = keys(row["active_versions"])
                counts["expiry_cited"] += len(cited)
                counts["expired"] += len(cited - active)
        if pred.get("source_mapping_ambiguous"):
            counts["ambiguous_source_cases"] += 1
        if not error and "retrieved_versions" in pred and expected == "answered" and not pred.get("source_mapping_ambiguous"):
            counts["retrieval_gold"] += len(gold)
            counts["retrieval_hit"] += len(gold & keys(pred["retrieved_versions"]))
        for verification in pred.get("verifications", []):
            verdict = verification.get("verdict")
            counts["verification_attempts"] += 1
            counts["verification_errors"] += verdict == "ERROR"
            counts["verification_mock"] += verdict == "mock"
            if verdict in ("verified", "rejected"):
                counts["verifiable"] += 1
                counts["verified"] += verdict == "verified"
        if not error and pred.get("query_seconds") is not None:
            latency.append(pred["query_seconds"])
        if pred.get("prepare_seconds") is not None:
            prepare.append(pred["prepare_seconds"])
        if pred.get("index_wait_seconds") is not None:
            wait.append(pred["index_wait_seconds"])
    n = counts["cases"]
    metrics = {
        "answer_em": fraction(counts["em"], counts["answerable"]),
        "answer_char_f1": fraction(counts["f1_sum"], counts["answerable"]),
        "status_accuracy": fraction(counts["status_correct"], n),
        "abstention_accuracy": fraction(counts["correct_abstentions"], counts["unanswerable"]),
        "answer_coverage": fraction(counts["answers"], n),
        "answer_with_citation_coverage": fraction(counts["answers_with_citations"], counts["citation_observed_answers"]),
        "error_rate": fraction(counts["errors"], n),
        "citation_version_recall": fraction(counts["gold_cited"], counts["citation_gold"]),
        "citation_version_precision": fraction(counts["gold_cited"], counts["cited"]),
        "expired_citation_rate": fraction(counts["expired"], counts["expiry_cited"]),
        "retrieved_version_recall": fraction(counts["retrieval_hit"], counts["retrieval_gold"]),
        "chain_verification_rate": fraction(counts["verified"], counts["verifiable"]),
        "chain_verification_error_rate": fraction(counts["verification_errors"], counts["verification_attempts"]),
    }
    return {"counts": dict(counts), "metrics": metrics,
            "timing": {"query_success_n": len(latency), "query_median_seconds": percentile(latency, .5),
                       "query_p95_seconds": percentile(latency, .95), "prepare_total_seconds": sum(prepare),
                       "index_wait_total_seconds": sum(wait)}}


def grouped_summary(rows):
    groups = {}
    for row in rows:
        group = row["case"].get("group", "legacy")
        groups.setdefault(group, []).append(row)
    return {"all": summarize(rows), "groups": {name: summarize(items) for name, items in sorted(groups.items())}}
