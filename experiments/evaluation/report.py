"""Render only saved evidence; screenshots are actual headless-browser captures."""
import argparse
from datetime import datetime, timezone
import hashlib
import html
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

from experiments.baselines.common import atomic_json


def esc(value):
    return html.escape(str(value))


def table(headers, rows):
    return "<table><thead><tr>" + "".join(f"<th>{esc(h)}</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join(f"<td>{esc(c)}</td>" for c in row) + "</tr>" for row in rows) + "</tbody></table>"


def page(title, body, badge):
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{esc(title)}</title>
<style>body{{font-family:"Microsoft YaHei",Arial,sans-serif;background:#f0f4f8;color:#172d40;margin:0;padding:40px;line-height:1.65}}main{{max-width:1300px;margin:auto}}h1{{margin:8px 0}}h2{{margin-top:30px}}.badge{{background:#164e63;color:white;padding:8px 16px;display:inline-block;border-radius:6px}}.card{{background:white;padding:24px;border-radius:12px;margin:18px 0;border:1px solid #d5e0ea}}table{{width:100%;border-collapse:collapse;font-size:14px}}td,th{{border-bottom:1px solid #d5e0ea;text-align:left;padding:10px;overflow-wrap:anywhere}}th{{background:#edf3f8}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}}.note{{color:#805000;background:#fff4d9;padding:16px}}footer{{color:#526779;margin-top:24px}}</style><main>
<div class="badge">{esc(badge)}</div><h1>{esc(title)}</h1>{body}<footer>TraceRAG · F | Generated from saved run artifacts. Screenshots do not replace raw evidence.</footer></main></html>'''


def write_report(directory):
    directory = Path(directory)
    config = json.loads((directory / "run_config.json").read_text(encoding="utf-8"))
    summary = json.loads((directory / "summary.json").read_text(encoding="utf-8"))
    rows = [json.loads(line) for line in (directory / "predictions.jsonl").read_text(encoding="utf-8").splitlines()]
    actual_modes = {json.dumps(r["prediction"].get("modes"), sort_keys=True) for r in rows if r["prediction"]["status"] != "ERROR"}
    badge = "REAL BASELINE RUN — NOT CHAIN VERIFIED"
    if config["method"] == "tracerag":
        badge = "FULL REAL API RUN" if config["full_real_required"] else "DIAGNOSTIC / MOCK ALLOWED — NOT FORMAL RESULTS"
    body = '<div class="card">' + table(["Method", "View", "QA", "Dataset", "Top K"], [[config["method"], config["view"], len(rows), config["dataset"]["dataset_sha256"][:16], config["top_k"]]]) + '</div>'
    body += '<h2>Metrics · explicit denominators</h2><div class="card">' + table(["Metric", "Value", "Numerator", "Denominator"], [
        [name, "N/A" if item["value"] is None else f"{item['value']:.4f}", item["numerator"], item["denominator"]]
        for name,item in summary["all"]["metrics"].items()]) + '</div>'
    body += '<h2>Timing and coverage</h2><div class="card"><pre>' + esc(json.dumps({"counts": summary["all"]["counts"], "timing": summary["all"]["timing"]}, ensure_ascii=False, indent=2)) + '</pre></div>'
    if "equal_task_weight" in summary:
        body += '<h2>相同任务等权统计（不删除原案例）</h2><div class="card"><pre>' + esc(json.dumps(summary["equal_task_weight"],ensure_ascii=False,indent=2)) + '</pre></div>'
    body += '<p class="note">' + esc(" | ".join(config["limits"])) + '</p>'
    body += '<h2>Per-case predictions</h2><div class="card">' + table(["Case", "Revision", "Expected", "Actual", "Answer", "Sources"], [
        [r["case"]["case_id"], r["logical_revision"], r["case"]["expected_status"], r["prediction"]["status"], r["prediction"].get("answer"), json.dumps(r["prediction"].get("cited_versions", []), ensure_ascii=False)] for r in rows]) + '</div>'
    body += '<h2>Observed modes</h2><pre>' + esc("\n".join(sorted(actual_modes))) + '</pre>'
    (directory / "report.html").write_text(page("TraceRAG Evaluation", body, badge), encoding="utf-8")
    # A separate compact case sheet provides a useful capture for every real case.
    cases_dir = directory / "case_reports"
    cases_dir.mkdir(exist_ok=True)
    for index,row in enumerate(rows, 1):
        pred = row["prediction"]
        shown = {k:v for k,v in pred.items() if k in ("answer", "status", "modes", "actual_revision", "cited_versions", "retrieval_sources", "verifications", "attempts", "query_seconds", "index_wait_seconds", "code")}
        text = '<div class="card"><h2>' + esc(row["case"]["question"]) + '</h2><pre>' + esc(json.dumps({"case": row["case"], "prediction": shown}, ensure_ascii=False, indent=2)) + '</pre></div>'
        (cases_dir / f"{index:03d}.html").write_text(page(row["case"]["case_id"], text, badge), encoding="utf-8")


def capture(path, destination, *, height=1500):
    """Capture a local evidence page. Uses a fresh hidden browser profile."""
    browser = next((str(p) for p in [Path("C:/Program Files/Google/Chrome/Application/chrome.exe"),
        Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")] if p.exists()), None)
    browser = browser or shutil.which("chromium") or shutil.which("google-chrome")
    if not browser:
        raise RuntimeError("No Chromium browser available; open report.html and capture manually")
    source, destination = Path(path).resolve(), Path(destination).resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise ValueError("Refusing to overwrite an existing screenshot")
    with tempfile.TemporaryDirectory(prefix="tracerag-f-capture-") as profile:
        result = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", "--disable-background-networking", "--hide-scrollbars",
            "--allow-file-access-from-files", f"--user-data-dir={profile}",
            "--window-size=1440," + str(height), "--screenshot=" + str(destination), source.as_uri()],
            capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode or not destination.is_file() or destination.read_bytes()[:8] != b"\x89PNG\r\n\x1a\n":
        raise RuntimeError("Browser capture failed; original HTML and JSON remain available")
    atomic_json(destination.with_suffix(".json"), {"captured_utc": datetime.now(timezone.utc).isoformat(),
        "source": str(source), "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "screenshot": str(destination), "screenshot_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "capture_method": "Chromium headless screenshot of saved evidence HTML"})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run", type=Path, help="regenerate report from saved run")
    p.add_argument("--capture", type=Path, help="existing evidence HTML to capture")
    p.add_argument("--png", type=Path)
    p.add_argument("--height", type=int, default=1500)
    args = p.parse_args()
    if args.run:
        write_report(args.run)
    if args.capture:
        if not args.png:
            p.error("--capture requires --png")
        capture(args.capture, args.png, height=args.height)


if __name__ == "__main__":
    main()
