import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

from experiments.baselines.common import ModelClient, validate_config, UPSTREAM
from experiments.baselines.dense_rag import DensePredictor, cosine
from experiments.baselines.hipporag_baseline import HippoPredictor
from experiments.evaluation.dataset_loader import load_dataset

ROOT = Path(__file__).resolve().parents[2]
CONFIG = {"upstream_revision":UPSTREAM, "parser_version":"utf8-v1", "llm_model":"test-llm",
          "embedding_model":"test-embedding", "llm_base_url":"https://example.invalid/v1",
          "embedding_base_url":"https://example.invalid/v1"}


class BaselineTests(unittest.TestCase):
    def setUp(self):
        self.dataset = load_dataset(ROOT / "datasets/samples")
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cache = Path(self.temp.name)

    def test_cosine_geometry_and_dimensions(self):
        self.assertAlmostEqual(cosine([1,0], [1,0]), 1)
        self.assertAlmostEqual(cosine([1,0], [0,1]), 0)
        with self.assertRaises(ValueError):
            cosine([1], [1,2])

    def test_dense_real_algorithm_with_fake_model_and_cache(self):
        calls, prompts = [], []
        def embed(texts):
            calls.append(texts)
            return [[1,0] if "周五" in t else [0,1] for t in texts]
        def complete(system, user):
            prompts.append(json.loads(user))
            return '{"answer":"周日","citations":[1]}'
        model = ModelClient(CONFIG, embed=embed, complete=complete)
        predictor = DensePredictor(self.dataset, CONFIG, self.cache, top_k=1, view="history", model=model)
        result = predictor.predict(self.dataset.cases[1])
        self.assertEqual(result["cited_versions"], [{"doc_id":"course-notice","version":2}])
        self.assertEqual(prompts[0]["documents"], [{"id":1,"text":"课程实验提交窗口为周日。"}])
        self.assertNotIn("gold", json.dumps(prompts))
        predictor.predict(self.dataset.cases[1])
        self.assertEqual(len(calls), 3)  # document batch once, question twice

    def test_dense_empty_active_view_no_model_call(self):
        def forbidden(*args):
            raise AssertionError("Empty corpus must not call model")
        result = DensePredictor(self.dataset,CONFIG,self.cache,model=ModelClient(CONFIG,embed=forbidden,complete=forbidden)).predict(self.dataset.cases[2])
        self.assertEqual(result["status"], "insufficient_evidence")

    def test_generated_unknown_source_is_error(self):
        model = ModelClient(CONFIG, complete=lambda *_:'{"answer":"周日","citations":[9]}')
        with self.assertRaises(ValueError):
            model.answer("question", [{"text":"data"}])

    def test_nonfinite_embedding_rejected(self):
        for vector in ([float("nan")], [float("inf")], [0]):
            with self.assertRaises(ValueError):
                ModelClient(CONFIG,embed=lambda _: [vector]).embeddings(["data"])

    def test_placeholder_model_config_rejected(self):
        with self.assertRaises(ValueError):
            validate_config(json.loads((ROOT / "experiments/config.example.json").read_text()))

    def test_upstream_native_qa_and_no_fabricated_citations(self):
        invocations = []
        class Rag:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def index(self, docs): self.docs = docs
            def retrieve(self, queries, num_to_retrieve):
                invocations.append(("retrieve",queries,num_to_retrieve))
                return [SimpleNamespace(docs=self.docs[:num_to_retrieve],answer=None)]
            def rag_qa(self,queries):
                invocations.append(("rag_qa",))
                queries[0].answer = "周五"
                return queries, [], []
        p = HippoPredictor(self.dataset,CONFIG,self.cache,top_k=1,factory=lambda *_:Rag())
        prediction = p.predict(self.dataset.cases[0])
        self.assertEqual(prediction["answer"], "周五")
        self.assertFalse(prediction["citations_available"])
        self.assertEqual(prediction["cited_versions"], [])
        self.assertEqual(prediction["retrieved_versions"], [{"doc_id":"course-notice","version":1}])
        self.assertEqual(invocations[-1], ("rag_qa",))

    def test_same_text_upstream_sources_remain_ambiguous(self):
        from experiments.baselines.common import chunks
        dataset = load_dataset(ROOT / "datasets/versioned")
        class Rag:
            def __enter__(self): return self
            def __exit__(self,*args): pass
            def index(self,docs): self.docs = docs
            def retrieve(self,queries,num_to_retrieve):
                return [SimpleNamespace(docs=[next(d for d in self.docs if "400100" in d)],answer=None)]
            def rag_qa(self,queries):
                queries[0].answer = "400100"
                return queries,[],[]
        p = HippoPredictor(dataset,CONFIG,self.cache,view="history",factory=lambda *_:Rag())
        case = next(c for c in dataset.cases if c["case_id"] == "contact-v2-same-text")
        prediction = p.predict(case)
        self.assertTrue(prediction["source_mapping_ambiguous"])
        self.assertEqual({v["version"] for v in prediction["retrieved_versions"]}, {1,2})


if __name__ == "__main__":
    unittest.main()
