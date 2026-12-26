import unittest
from experiments.evaluation.metrics import summarize, normalize, char_f1, percentile

GOLD = [{"doc_id":"a","version":2}]


def row(status="answered", *, answer="周日", cited=None, expected="answered", **kwargs):
    return {"case": {"expected_status":expected, "gold_answers":["周日"] if expected == "answered" else [],
                     "gold_versions":GOLD if expected == "answered" else []},
            "active_versions": GOLD + [{"doc_id":"b","version":1}],
            "prediction": {"status":status,"answer":answer,"cited_versions":GOLD if cited is None else cited, **kwargs}}


class MetricsTests(unittest.TestCase):
    def test_normalization(self):
        self.assertEqual(normalize(" Ａ１２，[1]。"), "a12")
        self.assertEqual(char_f1("周五", "周日"), .5)

    def test_errors_not_correct_abstention(self):
        report = summarize([row("ERROR", expected="insufficient_evidence", answer=None, cited=[]),
                            row("insufficient_evidence", expected="insufficient_evidence", answer=None, cited=[])])
        self.assertEqual(report["metrics"]["abstention_accuracy"]["value"], .5)
        self.assertEqual(report["metrics"]["error_rate"]["value"], .5)

    def test_answerable_errors_stay_in_em_denominator(self):
        metric = summarize([row(), row("ERROR")])["metrics"]["answer_em"]
        self.assertEqual(metric, {"value":.5,"numerator":1,"denominator":2})

    def test_empty_citations_not_perfect(self):
        report = summarize([row(cited=[])])["metrics"]
        self.assertIsNone(report["citation_version_precision"]["value"])
        self.assertEqual(report["citation_version_recall"]["value"], 0)
        self.assertIsNone(report["chain_verification_rate"]["value"])

    def test_non_gold_active_not_expired_and_duplicates_deduped(self):
        pred = row(cited=GOLD+GOLD+[{"doc_id":"b","version":1}, {"doc_id":"a","version":1}])
        report = summarize([pred])["metrics"]
        self.assertEqual(report["expired_citation_rate"], {"value":1/3,"numerator":1,"denominator":3})
        self.assertEqual(report["citation_version_precision"]["denominator"], 3)

    def test_missing_original_citations_are_na(self):
        report = summarize([row(citations_available=False, retrieved_versions=GOLD)])["metrics"]
        self.assertIsNone(report["citation_version_recall"]["value"])
        self.assertEqual(report["retrieved_version_recall"]["value"], 1)

    def test_mock_verification_never_counts_verified(self):
        report = summarize([row(verifications=[{"verdict":"mock"},{"verdict":"ERROR"},
            {"verdict":"verified","mode":"fabric","protocol_validated":True},
            {"verdict":"rejected","mode":"fabric","protocol_validated":True}])])
        self.assertEqual(report["metrics"]["chain_verification_rate"]["value"], .5)
        self.assertEqual(report["counts"]["verification_errors"], 1)
        self.assertEqual(report["counts"]["verification_mock"], 1)

    def test_latency_only_successful_and_nearest_rank(self):
        report = summarize([row(query_seconds=.1),row(query_seconds=.2),row("ERROR",query_seconds=900)])
        self.assertEqual(report["timing"]["query_p95_seconds"], .2)
        self.assertEqual(percentile([], .95), None)


if __name__ == "__main__":
    unittest.main()
