"""Explicit denominators; missing measurements are null, never fabricated zeroes."""
from collections import Counter
import math
import re
import unicodedata
import json

WEEKDAYS = {word: f"weekday:{i}" for i, words in enumerate((
    ("monday", "周一", "星期一", "礼拜一"), ("tuesday", "周二", "星期二", "礼拜二"),
    ("wednesday", "周三", "星期三", "礼拜三"), ("thursday", "周四", "星期四", "礼拜四"),
    ("friday", "周五", "星期五", "礼拜五"), ("saturday", "周六", "星期六", "礼拜六"),
    ("sunday", "周日", "周天", "星期日", "星期天", "礼拜日", "礼拜天")), 1) for word in words}


def equivalent(text):
    """Version 1: complete-answer weekday aliases only; never substring/LLM scoring."""
    normalized = normalize(text)
    return WEEKDAYS.get(normalized, normalized)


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
            counts["equivalent_em"] += answered and any(equivalent(pred.get("answer")) == equivalent(a) for a in case["gold_answers"])
            counts["f1_sum"] += max((char_f1(pred.get("answer"), a) for a in case["gold_answers"]), default=0) if answered else 0
        else:
            counts["unanswerable"] += 1
            counts["correct_abstentions"] += status == "insufficient_evidence"
        gold = keys(case["gold_versions"])
        annotation = row.get("evidence_annotation")
        if annotation and not annotation.get("human_confirmed"):
            counts["evidence_annotation_pending"] += 1
        if annotation and annotation.get("human_confirmed") and expected == "answered":
            sufficient = [keys(group) for group in annotation["sufficient_sets"]]
            for label, observable, available in (
                ("citation", keys(pred.get("cited_versions", [])), not error and pred.get("citations_available", True)),
                ("retrieval", keys(pred.get("retrieved_versions", [])), not error and "retrieved_versions" in pred and not pred.get("source_mapping_ambiguous"))):
                if available:
                    counts[label+"_sufficient_n"] += 1
                    counts[label+"_sufficient_hit"] += any(group <= observable for group in sufficient)
                    if annotation["kind"] == "multi_hop":
                        counts[label+"_multihop_n"] += 1
                        counts[label+"_multihop_hit"] += any(group <= observable for group in sufficient)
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
            counts["verification_protocol_errors"] += verification.get("error_category") == "protocol"
            counts["verification_http_errors"] += verification.get("error_category") == "http_or_transport"
            counts["verification_rejected"] += verdict == "rejected"
            if verdict in ("verified", "rejected") and verification.get("mode") == "fabric" and verification.get("protocol_validated") is True:
                counts["verifiable"] += 1
                counts["verified"] += verdict == "verified"
            elif verdict in ("verified", "rejected"):
                counts["verification_unvalidated"] += 1
        if not error and pred.get("query_seconds") is not None:
            latency.append(pred["query_seconds"])
        if pred.get("prepare_seconds") is not None:
            prepare.append(pred["prepare_seconds"])
        if pred.get("index_wait_seconds") is not None:
            wait.append(pred["index_wait_seconds"])
    n = counts["cases"]
    metrics = {
        "answer_em": fraction(counts["em"], counts["answerable"]),
        "answer_equivalent_em_v1": fraction(counts["equivalent_em"], counts["answerable"]),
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
        **{f"{label}_{metric}": fraction(counts[label+"_"+hit], counts[label+"_"+den])
           for label in ("citation", "retrieval") for metric,hit,den in (
               ("minimal_sufficiency_rate","sufficient_hit","sufficient_n"),
               ("multihop_completeness_rate","multihop_hit","multihop_n"))},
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
    tasks = {}
    for row in rows:
        case = row["case"]
        signature = json.dumps({"question":case.get("question",case.get("case_id")),
            "revision":row.get("logical_revision",case.get("as_of_revision")), "status":case["expected_status"],
            "answers":sorted(case["gold_answers"]), "gold":sorted(keys(case["gold_versions"]))},sort_keys=True)
        tasks.setdefault(signature, []).append(row)
    # Average every stochastic observation within a task, then weight tasks equally.
    task_reports = [summarize(items) for items in tasks.values()]
    balanced = {}
    for metric in summarize(rows)["metrics"]:
        values = [r["metrics"][metric]["value"] for r in task_reports if r["metrics"][metric]["value"] is not None]
        balanced[metric] = fraction(sum(values), len(values))
    return {"all": summarize(rows), "groups": {name: summarize(items) for name, items in sorted(groups.items())},
            "equal_task_weight": {"metrics":balanced,"unique_tasks":len(tasks),
                "duplicate_case_groups":[[r["case"].get("case_id") for r in items] for items in tasks.values() if len(items)>1]}}
