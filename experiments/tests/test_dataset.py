import copy
import json
from pathlib import Path
import tempfile
import unittest

from experiments.evaluation.dataset_loader import load_dataset, load_cases, version_key
from experiments.baselines.common import chunks

ROOT = Path(__file__).resolve().parents[2]


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset(ROOT / "datasets/versioned")

    def altered(self, change_events=None, change_cases=None):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            events, cases = copy.deepcopy(self.dataset.events), copy.deepcopy(self.dataset.cases)
            if change_events:
                change_events(events)
            if change_cases:
                change_cases(cases)
            for name, rows in (("events.jsonl", events), ("qa.jsonl", cases)):
                (path / name).write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
            return load_dataset(path)

    def test_legacy_samples(self):
        legacy = load_dataset(ROOT / "datasets/samples")
        self.assertEqual(len(legacy.cases), 3)
        self.assertEqual(legacy.documents(3), [])
        self.assertIn("周五", legacy.documents(1)[0]["content"])

    def test_size_and_stable_identity(self):
        self.assertEqual(len(self.dataset.events), 23)
        self.assertEqual(len(self.dataset.cases), 41)
        self.assertEqual(self.dataset.fingerprint, load_dataset(self.dataset.directory).fingerprint)

    def test_no_future_documents_and_no_fallback(self):
        self.assertEqual(self.dataset.documents(0, "history"), [])
        self.assertEqual(len(self.dataset.documents(1, "history")), 1)
        active = {d["doc_id"]: d["version"] for d in self.dataset.documents(18)}
        self.assertNotIn("deadline", active)
        self.assertNotIn("portal", active)
        self.assertEqual({d["doc_id"]: d["version"] for d in self.dataset.documents(19)}["deadline"], 3)

    def test_history_keeps_old_versions_but_not_future(self):
        history = self.dataset.documents(12, "history")
        self.assertEqual([d["version"] for d in history if d["doc_id"] == "deadline"], [1,2])
        self.assertEqual([d["version"] for d in self.dataset.documents(12) if d["doc_id"] == "deadline"], [2])

    def test_identical_text_distinct_versions(self):
        contact = [d for d in self.dataset.documents(15, "history") if d["doc_id"] == "contact"]
        self.assertEqual(contact[0]["content"], contact[1]["content"])
        self.assertNotEqual(contact[0]["version"], contact[1]["version"])

    def test_reject_future_gold(self):
        with self.assertRaises(ValueError):
            self.altered(change_cases=lambda rows: rows[1].update(gold_versions=[{"doc_id":"deadline","version":2}]))

    def test_reject_revision_out_of_range(self):
        with self.assertRaises(ValueError):
            self.altered(change_cases=lambda rows: rows[1].update(as_of_revision=999))

    def test_reject_duplicate_case(self):
        with self.assertRaises(ValueError):
            self.altered(change_cases=lambda rows: rows.append(copy.deepcopy(rows[0])))

    def test_reject_unknown_dependency(self):
        with self.assertRaises(ValueError):
            self.altered(change_events=lambda rows: rows[0]["payload"].update(depends_on=[{"doc_id":"missing","version":1}]))

    def test_reject_incorrect_previous_version(self):
        with self.assertRaises(ValueError):
            self.altered(change_events=lambda rows: rows[11]["payload"].update(expected_version=99))

    def test_reject_duplicate_operation(self):
        with self.assertRaises(ValueError):
            self.altered(change_events=lambda rows: rows[1]["payload"].update(operation_id=rows[0]["payload"]["operation_id"]))

    def test_reject_invalid_doc_id(self):
        with self.assertRaises(ValueError):
            self.altered(change_events=lambda rows: rows[0].update(doc_id="../bad"))

    def test_reject_inconsistent_abstention(self):
        with self.assertRaises(ValueError):
            self.altered(change_cases=lambda rows: rows[0].update(gold_answers=["invented"]))

    def test_reject_boolean_version(self):
        with self.assertRaises(ValueError):
            version_key({"doc_id":"deadline","version":True})

    def test_unicode_chunk_boundaries_match_b_parser(self):
        from contracts.models import VersionKey, HippoRagConfig
        from services.knowledge_service.indexing.parser import parse_document
        text = "通知😀你好\n" * 190
        ours = chunks([{"doc_id":"test", "version":1,"content":text}])
        config = HippoRagConfig("pinned", "utf8-v1", "llm", "embedding")
        theirs = parse_document(VersionKey("test",1), text.encode("utf-8"), config).chunks
        self.assertEqual([(c["text"],c["start_byte"],c["end_byte"]) for c in ours],
                         [(c.text,c.ref.start_byte,c.ref.end_byte) for c in theirs])


if __name__ == "__main__":
    unittest.main()
