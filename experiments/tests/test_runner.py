import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from experiments.baselines.common import atomic_json
from experiments.evaluation.api_client import ApiClient
from experiments.evaluation.compare import compare
from experiments.evaluation.run import main
from test_baselines import CONFIG
from test_client import FakeWire

ROOT = Path(__file__).resolve().parents[2]


class RunnerTests(unittest.TestCase):
    def test_replay_refuses_nonempty_ledger_before_any_write(self):
        client = ApiClient("http://localhost:8000", request=FakeWire())
        with tempfile.TemporaryDirectory() as temp, patch("experiments.evaluation.run.ApiClient",return_value=client), \
             patch.object(client,"list_documents",return_value={"items":[{"key":{"doc_id":"foreign","version":1}}]}), \
             patch.object(client,"write") as write:
            with self.assertRaisesRegex(ValueError,"active documents"):
                main(["replay","--dataset",str(ROOT/"datasets/samples"),"--allow-mock",
                      "--isolated-environment","test","--output",str(Path(temp)/"unused")])
            write.assert_not_called()

    def test_full_offline_cli_replay_and_evaluation_with_fake_http(self):
        wire = FakeWire(start=30)
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            config = directory / "config.json"
            atomic_json(config,CONFIG)
            client = ApiClient("http://localhost:8000",request=wire,sleep=lambda _:None)
            with patch("experiments.evaluation.run.ApiClient",return_value=client), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(["replay","--dataset",str(ROOT/"datasets/samples"),"--allow-mock",
                    "--isolated-environment","EXPLICIT-UNIT-TEST-ONLY","--namespace","testcli","--output",str(directory/"replay")]),0)
                self.assertEqual(main(["run","--dataset",str(ROOT/"datasets/samples"),"--method","tracerag",
                    "--config",str(config),"--revision-map",str(directory/"replay/revision_map.json"),
                    "--allow-mock","--output",str(directory/"trace")]),0)
            summary = json.loads((directory/"trace/summary.json").read_text())
            self.assertEqual(summary["all"]["metrics"]["answer_em"]["value"],1)
            self.assertIsNone(summary["all"]["metrics"]["chain_verification_rate"]["value"])
            self.assertTrue((directory/"trace/report.html").exists())
            with self.assertRaisesRegex(ValueError,"Mock-allowed"):
                compare([directory/"trace"],"active")

    def write_run(self, path, *, method="dense", view="active", top_k=5):
        path.mkdir()
        atomic_json(path/"run_config.json",{"method":method,"view":view,"top_k":top_k,"model_config":CONFIG,
            "dataset":{"dataset_sha256":"test-data"},"full_real_required":True})
        atomic_json(path/"summary.json",{"all":{"metrics":{}}})
        (path/"predictions.jsonl").write_text(json.dumps({"case":{"case_id":"test"},"prediction":{"status":"ERROR"}})+"\n")

    def test_compare_rejects_different_budget(self):
        with tempfile.TemporaryDirectory() as temp:
            a,b = Path(temp)/"a",Path(temp)/"b"
            self.write_run(a,top_k=5)
            self.write_run(b,method="hipporag",top_k=2)
            with self.assertRaisesRegex(ValueError,"Cannot compare"):
                compare([a,b],"active")

    def test_compare_checks_view_protocol(self):
        with tempfile.TemporaryDirectory() as temp:
            a = Path(temp)/"a"
            self.write_run(a,view="history")
            self.assertEqual(compare([a],"dynamic")["protocol"],"dynamic")
            with self.assertRaisesRegex(ValueError,"view"):
                compare([a],"active")


if __name__ == "__main__":
    unittest.main()
