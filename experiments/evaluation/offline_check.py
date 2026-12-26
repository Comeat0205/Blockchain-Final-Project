"""Run offline tests and read-only environment checks; create honest evidence pages."""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from experiments.baselines.common import atomic_json
from .api_client import ApiClient, ApiError
from .dataset_loader import describe, load_dataset
from .report import page, table, esc, capture
from .run import ROOT, create_output, git_info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--screenshots", action="store_true")
    args = p.parse_args()
    output = create_output(args.output)
    env = os.environ.copy()
    temp = ROOT / "runtime/evaluation/test-temp"
    temp.mkdir(parents=True, exist_ok=True)
    env.update({"PYTHONUTF8":"1", "TEMP":str(temp), "TMP":str(temp), "TMPDIR":str(temp)})
    command = [sys.executable, "-m", "unittest", "discover", "-s", "experiments/tests", "-v"]
    started = time.perf_counter()
    result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
    elapsed = time.perf_counter() - started
    log = result.stdout + result.stderr
    (output / "tests.txt").write_text(log, encoding="utf-8")
    count = re.search(r"Ran (\d+) tests?", log)
    environment = {"python":sys.version.split()[0], "packages": {name:importlib.util.find_spec(name) is not None
        for name in ("hipporag", "openai", "numpy", "fastapi", "uvicorn")},
        "configured_variables": {name:bool(os.environ.get(name)) for name in (
            "OPENAI_API_KEY","DASHSCOPE_API_KEY","TRACERAG_HIPPO_CONFIG","TRACERAG_BACKEND_URL")}}
    try:
        environment["localhost_backend"] = ApiClient("http://127.0.0.1:8000",timeout=2).health()
    except ApiError as exc:
        environment["localhost_backend"] = {"available":False, "code":exc.code}
    if shutil.which("docker"):
        try:
            docker = subprocess.run(["docker","info","--format","{{.ServerVersion}}"],capture_output=True,text=True,timeout=10,
                                    creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            environment["docker_engine_available"] = docker.returncode == 0
        except (OSError,subprocess.TimeoutExpired):
            environment["docker_engine_available"] = False
    else:
        environment["docker_engine_available"] = False
    dataset = load_dataset(ROOT / "datasets/versioned")
    info = {"kind":"OFFLINE_VERIFICATION_ONLY", "created_utc":datetime.now(timezone.utc).isoformat(),
            "git":git_info(), "test_command":["python",*command[1:]], "tests":int(count.group(1)) if count else None,
            "exit_code":result.returncode, "seconds":elapsed, "dataset":describe(dataset), "environment":environment,
            "tests_log_sha256":hashlib.sha256(log.encode("utf-8")).hexdigest(),
            "real_experiment_status":"NOT RUN — requires isolated full-real backend and authorized model configuration"}
    # Hash the exact uncommitted F sources so evidence remains reproducible before commit.
    info["source_hashes"] = {str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest()
        for base in (ROOT/"experiments",ROOT/"datasets") for path in sorted(base.rglob("*"))
        if path.suffix in (".py",".json",".jsonl",".md",".txt") and "results" not in path.parts and "__pycache__" not in path.parts}
    atomic_json(output / "offline_manifest.json", info)
    overview = '<p class="note">仅为离线代码与数据验证。未运行真实 Fabric／HippoRAG／百炼对照实验，不代表问答准确率。</p>'
    overview += '<div class="card">' + table(["验证项目","实际结果"],[
        ["测试数量",info["tests"]],["测试退出码",result.returncode],["耗时（秒）",f"{elapsed:.3f}"],
        ["文档／事件／QA",f"{info['dataset']['documents']} / {info['dataset']['events']} / {info['dataset']['qa']}"],
        ["数据集 SHA-256",dataset.fingerprint],["标注状态","作者核对；独立人工复核待完成"],
        ["真实模型实验","尚未运行"]]) + '</div>'
    overview += '<h2>本机环境只读检查</h2><div class="card"><pre>' + esc(json.dumps(environment,ensure_ascii=False,indent=2)) + '</pre></div>'
    (output/"01-overview.html").write_text(page("F 数据与评测 · 离线验收",overview,"OFFLINE ONLY · 无真实实验结论"),encoding="utf-8")
    (output/"02-tests.html").write_text(page("F 离线测试记录",'<div class="card"><pre>'+esc(log)+'</pre></div>',"OFFLINE TESTS · 含显式测试替身"),encoding="utf-8")
    audit_rows = []
    for case in dataset.cases:
        revision = dataset.revision(case)
        audit_rows.append([case["case_id"],revision,case.get("group"),case["expected_status"],
                           " / ".join(case["gold_answers"]) or "弃答", json.dumps(case["gold_versions"],ensure_ascii=False)])
    audit = '<p class="note">以下是预先标注的期望答案，不是模型预测或实测结果。禁止用它填充预测文件。</p>'
    audit += table(["Case","逻辑修订号","类型","预期状态","标准答案","支持版本"],audit_rows)
    (output/"03-dataset-audit.html").write_text(page("合成数据集标注审阅表",audit,"GOLD LABELS · 人工复核待完成"),encoding="utf-8")
    if args.screenshots:
        statuses = []
        for name,height in (("01-overview",1550),("02-tests",2600),("03-dataset-audit",3600)):
            try:
                capture(output/(name+".html"),output/"screenshots"/(name+".png"),height=height)
                statuses.append({"name":name,"status":"captured"})
            except Exception as exc:
                statuses.append({"name":name,"status":"ERROR","type":type(exc).__name__})
        atomic_json(output/"screenshot_status.json",statuses)
    print(json.dumps({k:info[k] for k in ("kind","tests","exit_code","real_experiment_status")},ensure_ascii=False,indent=2))
    print(f"Evidence: {output}")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
