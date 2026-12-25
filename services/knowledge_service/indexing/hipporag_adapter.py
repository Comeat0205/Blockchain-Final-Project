"""HippoRAG build wrapper used by TraceRAG indexing."""

from __future__ import annotations

import json
from math import isfinite
from pathlib import Path
from typing import Any, Sequence

from contracts.models import HippoRagConfig

HIPPO_DIRNAME = "hipporag"


def hipporag_dir(output_dir: Path) -> Path:
    return Path(output_dir) / HIPPO_DIRNAME


def make_hippo_config(save_dir: Path, config: HippoRagConfig):
    from hipporag.utils.config_utils import BaseConfig

    return BaseConfig(
        save_dir=str(save_dir),
        llm_name=config.llm_model,
        llm_base_url=config.llm_base_url,
        embedding_model_name=config.embedding_model,
        embedding_base_url=config.embedding_base_url,
        embedding_batch_size=8,
    )


def build_hipporag_index(passages: Sequence[str], config: HippoRagConfig, output_dir: Path) -> Path:
    save_dir = hipporag_dir(output_dir)
    save_dir.mkdir(parents=True, exist_ok=True)
    if not passages:
        return save_dir

    from hipporag import HippoRAG

    with HippoRAG(global_config=make_hippo_config(save_dir, config)) as rag:
        rag.index(docs=list(passages))
    return save_dir


def open_hipporag_index(save_dir: Path, config: HippoRagConfig) -> Any:
    from hipporag import HippoRAG

    rag = HippoRAG(global_config=make_hippo_config(save_dir, config))
    rag.prepare_retrieval_objects()
    return rag


def retrieve_passages(rag: Any, question: str, limit: int) -> list[tuple[str, float]]:
    solutions = rag.retrieve(queries=[question], num_to_retrieve=limit)
    if not solutions:
        return []
    solution = solutions[0]
    docs = list(solution.docs or [])
    scores = solution.doc_scores
    if scores is None:
        raise ValueError("HippoRAG retrieve returned no scores")
    score_values = [float(score) for score in list(scores)]
    if len(docs) != len(score_values):
        raise ValueError("HippoRAG retrieve returned mismatched docs and scores")
    ranked = []
    for text, score in zip(docs, score_values):
        if not isinstance(text, str) or not text:
            raise ValueError("HippoRAG retrieve returned an empty passage")
        if not isfinite(score):
            raise ValueError("HippoRAG retrieve returned a non-finite score")
        ranked.append((text, score))
    return ranked


def find_openie_state(save_dir: Path, llm_model: str, embedding_model: str) -> Path | None:
    working_dir = save_dir / f"{llm_model.replace('/', '_')}_{embedding_model.replace('/', '_')}"
    state_path = working_dir / "openie_state.json"
    if state_path.is_file():
        return state_path
    matches = sorted(save_dir.glob("*/openie_state.json"))
    return matches[0] if matches else None


def load_openie_docs(save_dir: Path, config: HippoRagConfig) -> list[dict]:
    state_path = find_openie_state(save_dir, config.llm_model, config.embedding_model)
    if state_path is None:
        return []
    payload = json.loads(state_path.read_text(encoding="utf-8"))
    docs = payload.get("docs", [])
    if not isinstance(docs, list):
        raise ValueError(f"invalid OpenIE state: {state_path}")
    return docs


def required_artifacts(save_dir: Path, config: HippoRagConfig) -> list[Path]:
    working_dir = save_dir / f"{config.llm_model.replace('/', '_')}_{config.embedding_model.replace('/', '_')}"
    return [
        working_dir / "index_manifest.json",
        working_dir / "openie_state.json",
        working_dir / "graph.pickle",
        working_dir / "chunk_embeddings" / "vdb_chunk.parquet",
        working_dir / "entity_embeddings" / "vdb_entity.parquet",
        working_dir / "fact_embeddings" / "vdb_fact.parquet",
    ]
