"""Pinned upstream retrieval and QA, without TraceRAG filtering or generation."""
import subprocess
import time
from pathlib import Path
from .common import UPSTREAM, chunks, identity


def assert_upstream(module):
    root = Path(module.__file__).resolve().parent
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    if result.returncode or result.stdout.strip() != UPSTREAM:
        raise RuntimeError("HippoRAG must be an editable checkout at the pinned commit")
    dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain"], capture_output=True, text=True)
    if dirty.returncode or dirty.stdout.strip():
        raise RuntimeError("HippoRAG checkout has uncommitted changes; baseline must be reproducible")


class HippoPredictor:
    def __init__(self, dataset, config, cache_dir, *, top_k=5, view="active", factory=None):
        self.dataset, self.config, self.cache_dir = dataset, config, Path(cache_dir)
        self.top_k, self.view, self.factory = top_k, view, factory
        self._ready = set()

    def make_rag(self, directory):
        if self.factory:
            return self.factory(directory, self.config, self.top_k)
        import hipporag
        from hipporag import HippoRAG
        from hipporag.utils.config_utils import BaseConfig
        assert_upstream(hipporag)
        config = BaseConfig(save_dir=str(directory), llm_name=self.config["llm_model"],
                            llm_base_url=self.config["llm_base_url"],
                            embedding_model_name=self.config["embedding_model"],
                            embedding_base_url=self.config["embedding_base_url"], embedding_batch_size=8,
                            retrieval_top_k=self.top_k, qa_top_k=self.top_k, temperature=0,
                            max_retry_attempts=0)
        key_env = self.config.get("api_key_env", "OPENAI_API_KEY")
        return HippoRAG(global_config=config, llm_api_key_env=key_env, embedding_api_key_env=key_env)

    def predict(self, case):
        start = time.perf_counter()
        sources = chunks(self.dataset.documents(self.dataset.revision(case), self.view))
        text_sources = {}
        for source in sources:
            text_sources.setdefault(source["text"], []).append(source)
        if not sources:
            return {"status": "insufficient_evidence", "answer": None, "cited_versions": [],
                    "citations_available": False, "retrieved_versions": [], "query_seconds": 0,
                    "prepare_seconds": 0, "total_seconds": time.perf_counter() - start}
        key = identity({"config": self.config, "texts": list(text_sources), "top_k": self.top_k})
        directory = self.cache_dir / key
        directory.mkdir(parents=True, exist_ok=True)
        cached = key in self._ready
        with self.make_rag(directory) as rag:
            # Upstream index is idempotent and validates its persistent artifact identity.
            rag.index(docs=list(text_sources))
            self._ready.add(key)
            prepare_seconds = time.perf_counter() - start
            query_start = time.perf_counter()
            retrieved = rag.retrieve(queries=[case["question"]], num_to_retrieve=self.top_k)
            if not retrieved:
                raise ValueError("Upstream returned no query solution")
            answer_results = rag.rag_qa(queries=retrieved)
            solution = answer_results[0][0]
            answer = solution.answer
            selected = list(retrieved[0].docs or [])[:self.top_k]
            if any(text not in text_sources for text in selected):
                raise ValueError("Upstream returned a passage outside the selected corpus")
            origins = [s for text in selected for s in text_sources[text]]
            # Original QA does not provide verified source citations. Do not invent them.
            return {"status": "answered" if answer and answer.strip() else "insufficient_evidence",
                    "answer": answer or None, "cited_versions": [], "citations_available": False,
                    "retrieved_versions": [{"doc_id": s["doc_id"], "version": s["version"]} for s in origins],
                    "retrieval_sources": [{"text": t, "origins": text_sources[t]} for t in selected],
                    "source_mapping_ambiguous": any(len(text_sources[t]) > 1 for t in selected),
                    "raw_solution": {"answer": answer, "docs": selected},
                    "prepare_seconds": prepare_seconds, "cache_hit_this_process": cached,
                    "query_seconds": time.perf_counter() - query_start,
                    "total_seconds": time.perf_counter() - start}
