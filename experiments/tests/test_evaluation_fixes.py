import copy
import unittest
import json
import tempfile
from pathlib import Path
from experiments.evaluation.api_client import ApiClient, ApiError
from experiments.evaluation.metrics import summarize, grouped_summary, equivalent
from test_metrics import row
from experiments.evaluation.dataset_loader import load_dataset
from experiments.evaluation.supplement import load_supplement


class VerificationTests(unittest.TestCase):
    def setUp(self):
        self.ref = {"chunk_id":"a:v1:b0-3","key":{"doc_id":"a","version":1},
                    "start_byte":0,"end_byte":3,"chunk_hash":"a"*64}
        self.response = {"mode":"fabric","ledger_revision":7,"ref":self.ref,"verdict":"verified","reason":None}

    def verify(self, body, status=200):
        return ApiClient("http://localhost",request=lambda *_:(status,{},body)).verify(self.ref,7)

    def test_actual_verified_and_rejected(self):
        self.assertEqual(self.verify(self.response)["verdict"],"verified")
        self.assertEqual(self.verify(dict(self.response,verdict="rejected",reason="not_selected"))["verdict"],"rejected")

    def test_mock_is_distinct(self):
        self.assertEqual(self.verify(dict(self.response,mode="mock",verdict="mock"))["verdict"],"mock")

    def test_protocol_errors_not_verified(self):
        for change in ({"mode":"mock"},{"mode":"unknown"},{"ledger_revision":8},
                       {"ledger_revision":True},{"ref":dict(self.ref,end_byte=4)},
                       {"ref":dict(self.ref,chunk_hash="b"*64)},{"reason":"not_selected"},
                       {"verdict":"rejected","reason":None}):
            with self.subTest(change=change), self.assertRaises(ApiError):
                self.verify(dict(self.response,**change))

    def test_missing_or_extra_fields_and_http_failure(self):
        bad=copy.deepcopy(self.response);del bad["ref"]
        for body,status in [(bad,200),(dict(self.response,extra=True),200),({"code":"DEPENDENCY_UNAVAILABLE"},503)]:
            with self.subTest(status=status), self.assertRaises(ApiError):self.verify(body,status)

    def test_old_unvalidated_predictions_never_count_verified(self):
        report=summarize([row(verifications=[self.response])])
        self.assertIsNone(report["metrics"]["chain_verification_rate"]["value"])
        self.assertEqual(report["counts"]["verification_unvalidated"],1)


class ScoringTests(unittest.TestCase):
    def test_weekday_equivalence_keeps_legacy_em(self):
        data=row(answer=" Friday. ");data["case"]["gold_answers"]=["周五"]
        report=summarize([data])["metrics"]
        self.assertEqual(report["answer_em"]["value"],0)
        self.assertEqual(report["answer_equivalent_em_v1"]["value"],1)

    def test_complete_answer_only_and_seven_days(self):
        for a,b in [("Monday.","星期一"),("TUESDAY","周二"),("Wednesday","星期三"),
                    ("Thursday","周四"),("Friday","星期五"),("Saturday","周六"),("Sunday","星期天")]:
            self.assertEqual(equivalent(a),equivalent(b))
        self.assertNotEqual(equivalent("not Friday"),equivalent("周五"))
        self.assertNotEqual(equivalent("周五或周日"),equivalent("周五"))
        self.assertNotEqual(equivalent("Friday is the deadline"),equivalent("周五"))

    def test_independent_sources_one_is_sufficient_but_not_full_recall(self):
        data=copy.deepcopy(row());a,b={"doc_id":"a","version":2},{"doc_id":"b","version":1}
        data["case"]["gold_versions"]=[a,b]
        data["evidence_annotation"]={"human_confirmed":True,"kind":"independent","sufficient_sets":[[a],[b]]}
        report=summarize([data])["metrics"]
        self.assertEqual(report["citation_version_recall"]["value"],.5)
        self.assertEqual(report["citation_minimal_sufficiency_rate"]["value"],1)
        self.assertIsNone(report["citation_multihop_completeness_rate"]["value"])

    def test_multihop_missing_one_and_pending_are_distinct(self):
        data=copy.deepcopy(row());a,b={"doc_id":"a","version":2},{"doc_id":"b","version":1}
        data["case"]["gold_versions"]=[a,b]
        data["evidence_annotation"]={"human_confirmed":True,"kind":"multi_hop","sufficient_sets":[[a,b]]}
        self.assertEqual(summarize([data])["metrics"]["citation_multihop_completeness_rate"]["value"],0)
        data["prediction"]["cited_versions"]=[a,b]
        self.assertEqual(summarize([data])["metrics"]["citation_multihop_completeness_rate"]["value"],1)
        data["evidence_annotation"]["human_confirmed"]=False
        self.assertIsNone(summarize([data])["metrics"]["citation_minimal_sufficiency_rate"]["value"])

    def test_equal_task_weight_does_not_choose_best_duplicate(self):
        a=copy.deepcopy(row());b=copy.deepcopy(row(answer="错"));c=copy.deepcopy(row())
        for r,name in [(a,"latest"),(b,"explicit"),(c,"other")]:
            r["case"].update(case_id=name,question="same" if name!="other" else "other")
            r["logical_revision"]=23
        report=grouped_summary([a,b,c])
        self.assertEqual(report["all"]["metrics"]["answer_em"]["value"],2/3)
        self.assertEqual(report["equal_task_weight"]["metrics"]["answer_em"]["value"],.75)
        self.assertEqual(report["equal_task_weight"]["unique_tasks"],2)


class SupplementTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(__file__).resolve().parents[2]
        self.dataset=load_dataset(self.root/'datasets/versioned')
        self.path=self.root/'datasets/versioned/evidence_annotations.proposed.json'

    def test_proposed_labels_are_all_pending(self):
        data=load_supplement(self.path,self.dataset)
        self.assertEqual(len(data['cases']),29)
        self.assertTrue(all(v['human_confirmed'] is False for v in data['cases'].values()))

    def test_cannot_claim_human_confirmation_without_provenance(self):
        data=json.loads(self.path.read_text(encoding='utf-8'))
        data['cases']['deadline-v1']['human_confirmed']=True
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'labels.json';p.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'reviewer and time'):load_supplement(p,self.dataset)

    def test_future_evidence_rejected(self):
        data=json.loads(self.path.read_text(encoding='utf-8'))
        data['cases']['deadline-v1']['sufficient_sets']=[[{'doc_id':'deadline','version':2}]]
        with tempfile.TemporaryDirectory() as temp:
            p=Path(temp)/'labels.json';p.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaisesRegex(ValueError,'inactive'):load_supplement(p,self.dataset)
