import json
from pathlib import Path
import tempfile
import unittest
from experiments.baselines.common import atomic_json
from experiments.evaluation.run import create_output, export_summary, safe_config
from experiments.evaluation.report import write_report
from experiments.ports import evaluate


class OutputTests(unittest.TestCase):
    def test_old_results_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "run"
            create_output(path)
            with self.assertRaises(FileExistsError):
                create_output(path)

    def test_secret_config_keys_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "config.json"
            path.write_text('{"api_key":"do-not-persist"}')
            with self.assertRaises(ValueError):
                safe_config(path)

    def test_summary_report_errors_and_html_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            rows = [{"case":{"case_id":"case<script>","question":"<script>alert(1)</script>","as_of_revision":1,
                             "expected_status":"answered","gold_answers":["周五"],"gold_versions":[{"doc_id":"a","version":1}]},
                     "logical_revision":1, "active_versions":[],
                     "prediction":{"status":"ERROR","answer":None,"cited_versions":[],"code":"MODEL_FAILED"}}]
            summary = export_summary(directory,rows)
            atomic_json(directory / "run_config.json", {"method":"tracerag","view":"active","dataset":{"dataset_sha256":"abc"},"top_k":5,"full_real_required":False,"limits":["test double only"]})
            (directory / "predictions.jsonl").write_text(json.dumps(rows[0])+"\n",encoding="utf-8")
            write_report(directory)
            html = (directory / "case_reports/001.html").read_text(encoding="utf-8")
            self.assertNotIn("<script>",html)
            self.assertIn("MOCK ALLOWED", html)
            self.assertEqual(summary["all"]["counts"]["errors"],1)
            self.assertIn("N/A",(directory / "summary.csv").read_text(encoding="utf-8-sig"))

    def test_legacy_predictor_adapter_handles_failure(self):
        class Failed:
            def predict(self,case):
                raise TimeoutError()
        case = {"expected_status":"insufficient_evidence","gold_answers":[],"gold_versions":[]}
        report = evaluate([case], Failed())
        self.assertEqual(report["metrics"]["abstention_accuracy"]["value"],0)
        self.assertEqual(report["metrics"]["error_rate"]["value"],1)


if __name__ == "__main__":
    unittest.main()
