"""Compare saved real runs only after checking dataset, model, cases and budget."""
import argparse
import csv
import json
from pathlib import Path
from experiments.baselines.common import atomic_json
from .report import page, table
from .run import create_output


def compare(directories, protocol):
    runs, reference = [], None
    for directory in map(Path, directories):
        config = json.loads((directory/"run_config.json").read_text(encoding="utf-8"))
        summary = json.loads((directory/"summary.json").read_text(encoding="utf-8"))
        predictions = [json.loads(line) for line in (directory/"predictions.jsonl").read_text(encoding="utf-8").splitlines()]
        identity = (config["dataset"]["dataset_sha256"],config["model_config"],config["top_k"],
                    config.get("scoring_version"),config.get("evidence_annotations"),
                    [r["case"]["case_id"] for r in predictions])
        if reference is None:
            reference = identity
        elif identity != reference:
            raise ValueError("Cannot compare different datasets, model configurations, K or case sets")
        if config["method"] == "tracerag":
            if not config["full_real_required"]:
                raise ValueError("Mock-allowed run cannot enter formal comparison")
            for row in predictions:
                if row["prediction"]["status"] != "ERROR" and row["prediction"].get("modes") != {"ledger":"fabric","retrieval":"hipporag","generation":"bailian"}:
                    raise ValueError("Non-real TraceRAG prediction")
        expected_view = "active" if protocol == "active" or config["method"] == "tracerag" else "history"
        if config["view"] != expected_view:
            raise ValueError("Run view does not match selected comparison protocol")
        runs.append({"directory":str(directory),"method":config["method"],"view":config["view"],"summary":summary})
    if len({r["method"] for r in runs}) != len(runs):
        raise ValueError("One run per method per comparison")
    return {"protocol":protocol,"runs":runs,
            "notes":["Dynamic protocol compares version-validity mechanisms, not model quality alone.",
                     "Cited-version recall and retrieved-version recall are different measurements.",
                     "Original HippoRAG citation metrics are N/A; ambiguous text-to-version retrieval mappings excluded.",
                     "Only actually executed runs are included; missing methods are not imputed."]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--runs",nargs="+",type=Path,required=True)
    p.add_argument("--protocol",choices=("active","dynamic"),required=True)
    p.add_argument("--output",type=Path,required=True)
    args = p.parse_args()
    result = compare(args.runs,args.protocol)
    output = create_output(args.output)
    atomic_json(output/"comparison.json",result)
    names = [r["method"] for r in result["runs"]]
    metrics = list(result["runs"][0]["summary"]["all"]["metrics"])
    rows = []
    for name in metrics:
        values = []
        for run in result["runs"]:
            item = run["summary"]["all"]["metrics"][name]
            values.append("N/A" if item["value"] is None else f"{item['value']:.4f} ({item['numerator']}/{item['denominator']})")
        rows.append([name,*values])
    with (output/"comparison.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["metric",*names])
        writer.writerows(rows)
    body = '<p class="note">' + " ".join(result["notes"]) + '</p><div class="card">' + table(["Metric",*names],rows) + '</div>'
    (output/"comparison.html").write_text(page("TraceRAG Method Comparison",body,"SAVED RUNS · "+args.protocol.upper()),encoding="utf-8")


if __name__ == "__main__":
    main()
