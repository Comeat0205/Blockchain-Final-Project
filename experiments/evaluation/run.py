"""CLI: validate, preflight, replay, run. No remote writes in validate/preflight/run."""
from __future__ import annotations
import argparse
import csv
from datetime import datetime, timezone
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import subprocess
import time
import uuid

from experiments.baselines.common import atomic_json, validate_config
from .api_client import ApiClient, ApiError, TracePredictor, namespaced_event, replay
from .dataset_loader import describe, load_dataset
from .metrics import grouped_summary

ROOT = Path(__file__).resolve().parents[2]


def git_info():
    def git(*args):
        p = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
        return p.stdout.strip() if p.returncode == 0 else None
    return {"commit": git("rev-parse", "HEAD"), "branch": git("branch", "--show-current"),
            "dirty": bool(git("status", "--porcelain"))}


def safe_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    allowed = {"upstream_revision", "parser_version", "llm_model", "embedding_model", "llm_base_url",
               "embedding_base_url", "api_key_env"}
    if set(config) - allowed:
        raise ValueError("Unexpected model config keys; never put secrets in configuration")
    validate_config(config)
    return config


def create_output(path):
    path = Path(path)
    # Never overwrite an old experiment, including a partial failed replay.
    path.mkdir(parents=True, exist_ok=False)
    return path


def save_jsonl(path, row):
    with Path(path).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
        stream.flush()


def export_summary(output, rows):
    summary = grouped_summary(rows)
    atomic_json(output / "summary.json", summary)
    with (output / "summary.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["group", "metric", "value", "numerator", "denominator"])
        for name, report in [("all", summary["all"]), *summary["groups"].items()]:
            for metric, value in report["metrics"].items():
                writer.writerow([name, metric, "N/A" if value["value"] is None else value["value"],
                                 value["numerator"], value["denominator"]])
        for metric,value in summary["equal_task_weight"]["metrics"].items():
            writer.writerow(["equal_task_weight",metric,"N/A" if value["value"] is None else value["value"],
                             value["numerator"],value["denominator"]])
    return summary


def manifest(args, dataset, config=None):
    packages = {}
    for package in ("openai", "hipporag", "numpy"):
        try:
            packages[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            packages[package] = None
    return {"created_utc": datetime.now(timezone.utc).isoformat(), "git": git_info(),
            "python": platform.python_version(), "platform": platform.platform(), "packages": packages,
            "dataset": describe(dataset), "method": getattr(args, "method", None),
            "view": getattr(args, "view", None), "top_k": getattr(args, "top_k", None),
            "model_config": config, "base_url": getattr(args, "base_url", None),
            "full_real_required": not getattr(args, "allow_mock", False),
            "limits": ["See datasets/reviews/qa-human-review.json for original QA review; new sufficient-evidence labels need separate confirmation.",
                       "TraceRAG citations are final evidence, not raw retrieved candidates.",
                       "Original HippoRAG has no verified generation citations; citation metrics N/A.",
                       "Prompts and verification differ across methods; equal model does not isolate generation effects."]}


def check_health(client, allow_mock=False):
    health = client.health()
    headers = health["headers"]
    if not allow_mock and (health["body"].get("mode") != "fabric" or
        headers.get("x-tracerag-retrieval-mode") != "hipporag" or
        headers.get("x-tracerag-generation-mode") != "bailian"):
        raise ValueError("Backend is not full-real Fabric/HippoRAG/Bailian")
    return health


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("validate", "preflight", "replay", "run"):
        s = sub.add_parser(name)
        s.add_argument("--dataset", type=Path, default=ROOT / "datasets/versioned")
        if name in ("preflight", "replay", "run"):
            s.add_argument("--base-url", default=os.environ.get("TRACERAG_BACKEND_URL", "http://127.0.0.1:8000"))
            s.add_argument("--allow-mock", action="store_true", help="diagnostic only; never a real experiment")
        if name in ("replay", "run"):
            s.add_argument("--output", type=Path, required=True)
        if name == "replay":
            s.add_argument("--isolated-environment", required=True, help="A/D-confirmed dedicated ledger/runtime identifier; not merely a namespace")
            s.add_argument("--namespace", default="f" + uuid.uuid4().hex[:10])
        if name == "run":
            s.add_argument("--method", choices=("dense", "hipporag", "tracerag"), required=True)
            s.add_argument("--view", choices=("active", "history"), default="active")
            s.add_argument("--config", type=Path, required=True, help="confirmed team model configuration, no secrets")
            s.add_argument("--revision-map", type=Path)
            s.add_argument("--cache", type=Path, default=ROOT / "runtime/evaluation/baselines")
            s.add_argument("--top-k", type=int, choices=range(1, 21), default=5)
            s.add_argument("--limit", type=int)
            s.add_argument("--evidence-labels", type=Path, help="F-only human-confirmed sufficient evidence annotations")
            s.add_argument("--screenshots", action="store_true", help="capture overview and representative saved cases")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    dataset = load_dataset(args.dataset)
    if args.command == "validate":
        print(json.dumps(describe(dataset), ensure_ascii=False, indent=2))
        return 0
    client = ApiClient(args.base_url)
    if args.command == "preflight":
        print(json.dumps({"health": check_health(client, args.allow_mock),
                          "documents": client.list_documents()}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "replay":
        # Check the public document snapshot before any writes. Dedicated deployment
        # still prevents concurrent writers; a namespace alone cannot isolate a corpus.
        health = check_health(client, args.allow_mock)
        initial_documents = client.list_documents()
        if initial_documents["items"]:
            raise ValueError("Eval ledger has active documents; stop without modifying existing data")
        for doc in sorted({e["doc_id"] for e in dataset.events}):
            doc_id = namespaced_event(next(e for e in dataset.events if e["doc_id"] == doc), args.namespace)["doc_id"]
            if client.history(doc_id):
                raise ValueError("Namespace already exists; use a fresh run namespace")
        output = create_output(args.output)
        info = manifest(args, dataset)
        info.update({"isolation": args.isolated_environment, "health": health, "namespace": args.namespace,
                     "initial_document_snapshot": initial_documents})
        atomic_json(output / "run_config.json", info)
        try:
            state = replay(dataset, client, args.namespace, lambda value: atomic_json(output / "revision_map.json", value))
        except Exception as exc:
            atomic_json(output / "replay_error.json", {"error": type(exc).__name__,
                "code": getattr(exc, "code", "REPLAY_FAILED"), "attempts": getattr(exc, "attempts", [])})
            raise
        atomic_json(output / "write_timings.json", {"events": [{"logical_revision": e["logical_revision"],
            "attempts": e["attempts"]} for e in state["events"]]})
        print(f"Replayed {len(state['events'])} events; receipts: {output / 'revision_map.json'}")
        return 0
    config = safe_config(args.config)
    if args.limit is not None and args.limit < 1:
        raise ValueError("limit must be positive")
    info = manifest(args, dataset, config)
    info["scoring_version"] = "strict-legacy+weekday-equivalence-v1+evidence-v1"
    annotations = {}
    if args.evidence_labels:
        from .supplement import load_supplement
        supplement = load_supplement(args.evidence_labels, dataset)
        info["evidence_annotations"] = supplement
        annotations = supplement["cases"]
    if args.method == "tracerag":
        if args.view != "active":
            raise ValueError("TraceRAG always uses active view; history challenge applies only to baselines")
        if not args.revision_map:
            raise ValueError("TraceRAG requires --revision-map from successful replay")
        mapping = json.loads(args.revision_map.read_text(encoding="utf-8"))
        if not mapping.get("complete") or mapping.get("dataset_sha256") != dataset.fingerprint:
            raise ValueError("Incomplete replay or mismatched dataset")
        info["health"] = check_health(client, args.allow_mock)
        predictor = TracePredictor(client, mapping, args.top_k, not args.allow_mock)
    elif args.method == "dense":
        from experiments.baselines.dense_rag import DensePredictor
        predictor = DensePredictor(dataset, config, args.cache / "dense", top_k=args.top_k, view=args.view)
    else:
        from experiments.baselines.hipporag_baseline import HippoPredictor
        predictor = HippoPredictor(dataset, config, args.cache / "hipporag", top_k=args.top_k, view=args.view)
    output = create_output(args.output)
    atomic_json(output / "run_config.json", info)
    if args.method == "tracerag":
        atomic_json(output / "revision_map.json", mapping)
    rows = []
    for case in dataset.cases[:args.limit]:
        started = time.perf_counter()
        try:
            prediction = predictor.predict(case)
        except Exception as exc:
            prediction = {"status": "ERROR", "answer": None, "cited_versions": [],
                          "error_type": type(exc).__name__, "code": getattr(exc, "code", "PREDICT_FAILED"),
                          "total_seconds": time.perf_counter() - started, "attempts": getattr(exc, "attempts", [])}
        revision = dataset.revision(case)
        row = {"case": case, "logical_revision": revision,
               "active_versions": [{"doc_id": d["doc_id"], "version": d["version"]} for d in dataset.documents(revision)],
               "prediction": prediction}
        rows.append(row)
        if case["case_id"] in annotations:
            row["evidence_annotation"] = annotations[case["case_id"]]
        save_jsonl(output / "predictions.jsonl", row)
        print(f"{case['case_id']}: {prediction['status']}", flush=True)
    summary = export_summary(output, rows)
    from .report import write_report
    write_report(output)
    if args.screenshots:
        from .report import capture
        screenshot_log = []
        targets = [(output / "report.html", "01-summary.png", 2400)]
        seen = set()
        for i, row in enumerate(rows, 1):
            group = row["case"].get("group", "legacy")
            if group not in seen:
                seen.add(group)
                targets.append((output / "case_reports" / f"{i:03d}.html", f"case-{i:03d}.png", 1500))
        for source, name, height in targets:
            try:
                capture(source, output / "screenshots" / name, height=height)
                screenshot_log.append({"source": str(source), "file": name, "status": "captured"})
            except Exception as exc:
                screenshot_log.append({"source": str(source), "file": name, "status": "ERROR", "type": type(exc).__name__})
        atomic_json(output / "screenshot_status.json", screenshot_log)
    print(json.dumps(summary["all"], ensure_ascii=False, indent=2))
    return 2 if summary["all"]["counts"].get("errors", 0) else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, ApiError, OSError) as exc:
        print(f"STOP: {type(exc).__name__}: {exc}")
        raise SystemExit(2)
