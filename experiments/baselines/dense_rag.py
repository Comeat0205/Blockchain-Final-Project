"""Real embedding/cosine RAG, with persistent F-owned embedding cache."""
import json
import math
import time
from pathlib import Path
from .common import ModelClient, atomic_json, chunks, identity


def cosine(a, b):
    if len(a) != len(b) or not a:
        raise ValueError("Embedding dimension mismatch")
    divisor = math.sqrt(sum(x*x for x in a) * sum(x*x for x in b))
    if not divisor:
        raise ValueError("Zero embedding vector")
    return sum(x*y for x,y in zip(a,b)) / divisor


class DensePredictor:
    def __init__(self, dataset, config, cache_dir, *, top_k=5, view="active", model=None):
        self.dataset, self.config, self.cache_dir = dataset, config, Path(cache_dir)
        self.top_k, self.view = top_k, view
        self.model = model or ModelClient(config)

    def predict(self, case):
        start = time.perf_counter()
        documents = self.dataset.documents(self.dataset.revision(case), self.view)
        candidates = chunks(documents)
        identity_config = {k: v for k,v in self.config.items() if k != "api_key_env"}
        cache = self.cache_dir / (identity({"config": identity_config, "chunks": candidates}) + ".json")
        cached = cache.exists()
        if cached:
            vectors = json.loads(cache.read_text(encoding="utf-8"))["vectors"]
        else:
            vectors = []
            for i in range(0, len(candidates), 8):
                vectors.extend(self.model.embeddings([c["text"] for c in candidates[i:i+8]]))
            atomic_json(cache, {"vectors": vectors, "chunks": candidates})
        prepare_seconds = time.perf_counter() - start
        query_start = time.perf_counter()
        if candidates:
            query_vector = self.model.embeddings([case["question"]])[0]
            order = sorted(range(len(candidates)), key=lambda i: (-cosine(vectors[i], query_vector), i))[:self.top_k]
            selected = [dict(candidates[i], score=cosine(vectors[i], query_vector)) for i in order]
            answer, cited = self.model.answer(case["question"], selected)
        else:
            selected, cited, answer = [], [], None
        return {"status": "answered" if answer else "insufficient_evidence", "answer": answer,
                "cited_versions": [{"doc_id": c["doc_id"], "version": c["version"]} for c in cited],
                "retrieved_versions": [{"doc_id": c["doc_id"], "version": c["version"]} for c in selected],
                "citations_available": True, "sources": selected, "cited_chunks": cited,
                "prepare_seconds": prepare_seconds, "cache_hit": cached,
                "query_seconds": time.perf_counter() - query_start, "total_seconds": time.perf_counter() - start}
