import json
from pathlib import Path

import pytest

from contracts.models import HippoRagConfig, VersionKey
from services.knowledge_service.indexing.api import build_index, parse_document
from services.knowledge_service.indexing.identity import compute_index_id
from services.knowledge_service.indexing.mapping import hipporag_chunk_id
from services.knowledge_service.indexing.store import (
    FACT_SOURCES_NAME,
    MANIFEST_NAME,
    SOURCE_MAP_NAME,
    read_json,
)

CONFIG = HippoRagConfig(
    "d5c8329422e0a0b834a15874545cb6a74b4f9b26",
    "utf8-v1",
    "gpt-4o-mini",
    "text-embedding-3-small",
)


def parse(doc_id: str, version: int, text: str):
    return parse_document(VersionKey(doc_id, version), text.encode("utf-8"), CONFIG)


def fake_hipporag_build(passages, config, output_dir):
    save_dir = Path(output_dir) / "hipporag"
    working = save_dir / f"{config.llm_model}_{config.embedding_model}"
    (working / "chunk_embeddings").mkdir(parents=True)
    (working / "entity_embeddings").mkdir(parents=True)
    (working / "fact_embeddings").mkdir(parents=True)
    (working / "index_manifest.json").write_text("{}", encoding="utf-8")
    (working / "graph.pickle").write_bytes(b"graph")
    (working / "chunk_embeddings" / "vdb_chunk.parquet").write_bytes(b"chunk")
    (working / "entity_embeddings" / "vdb_entity.parquet").write_bytes(b"entity")
    (working / "fact_embeddings" / "vdb_fact.parquet").write_bytes(b"fact")
    docs = []
    for text in passages:
        docs.append(
            {
                "idx": hipporag_chunk_id(text),
                "passage": text,
                "extracted_entities": [text[:2]],
                "extracted_triples": [[text[:2], "相关", text[-2:]]],
            }
        )
    (working / "openie_state.json").write_text(
        json.dumps({"docs": docs}, ensure_ascii=False),
        encoding="utf-8",
    )
    (save_dir / "indexed_passages.json").write_text(
        json.dumps(list(passages), ensure_ascii=False),
        encoding="utf-8",
    )
    return save_dir


@pytest.fixture
def mocked_hipporag(monkeypatch):
    monkeypatch.setattr(
        "services.knowledge_service.indexing.builder.build_hipporag_index",
        fake_hipporag_build,
    )


def test_build_index_persists_manifest_sources_and_artifacts(tmp_path, mocked_hipporag):
    documents = [
        parse("doc-b", 1, "学生事务中心负责审核奖学金申请材料。"),
        parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。"),
    ]
    output_dir = tmp_path / "index"
    manifest = build_index(documents, CONFIG, output_dir)

    assert manifest.index_id == compute_index_id(manifest.versions, CONFIG)
    assert [item.key.doc_id for item in manifest.versions] == ["doc-a", "doc-b"]
    stored = read_json(output_dir / MANIFEST_NAME)
    assert stored["index_id"] == manifest.index_id
    source_map = read_json(output_dir / SOURCE_MAP_NAME)
    assert {item["chunk_id"] for item in source_map["chunks"]} == {
        "doc-a:v1:b0-60",
        "doc-b:v1:b0-54",
    }
    facts = read_json(output_dir / FACT_SOURCES_NAME)["facts"]
    assert facts
    assert all(fact["sources"] for fact in facts)
    assert (output_dir / "hipporag" / "gpt-4o-mini_text-embedding-3-small" / "graph.pickle").is_file()


def test_duplicate_text_keeps_every_source(tmp_path, mocked_hipporag):
    text = "学生事务中心负责审核奖学金申请材料。"
    documents = [parse("doc-a", 1, text), parse("doc-b", 1, text)]
    output_dir = tmp_path / "dup"
    build_index(documents, CONFIG, output_dir)

    source_map = read_json(output_dir / SOURCE_MAP_NAME)
    hippo_id = hipporag_chunk_id(text)
    assert source_map["hipporag_to_chunks"][hippo_id] == ["doc-a:v1:b0-54", "doc-b:v1:b0-54"]
    indexed = json.loads((output_dir / "hipporag" / "indexed_passages.json").read_text(encoding="utf-8"))
    assert indexed == [text]

    facts = read_json(output_dir / FACT_SOURCES_NAME)["facts"]
    source_ids = {source["chunk_id"] for fact in facts for source in fact["sources"]}
    assert source_ids == {"doc-a:v1:b0-54", "doc-b:v1:b0-54"}
    versions = {(source["doc_id"], source["version"]) for fact in facts for source in fact["sources"]}
    assert versions == {("doc-a", 1), ("doc-b", 1)}


def test_index_id_is_independent_of_input_order(tmp_path, mocked_hipporag):
    first = parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")
    second = parse("doc-b", 1, "A 类奖学金由学生事务中心负责管理。")
    left = build_index([first, second], CONFIG, tmp_path / "left")
    right = build_index([second, first], CONFIG, tmp_path / "right")
    assert left.index_id == right.index_id
    assert left.config_id == right.config_id


def test_rejects_two_versions_of_the_same_document(tmp_path, mocked_hipporag):
    documents = [
        parse("course-notice", 1, "课程实验提交窗口为周五。"),
        parse("course-notice", 2, "课程实验提交窗口为周日。"),
    ]
    with pytest.raises(ValueError, match="multiple versions"):
        build_index(documents, CONFIG, tmp_path / "mixed")


def test_empty_snapshot_writes_manifest_without_hipporag_passages(tmp_path, mocked_hipporag):
    output_dir = tmp_path / "empty"
    manifest = build_index([], CONFIG, output_dir)
    assert manifest.versions == ()
    assert read_json(output_dir / SOURCE_MAP_NAME)["chunks"] == []
    assert read_json(output_dir / FACT_SOURCES_NAME)["facts"] == []
    assert (output_dir / MANIFEST_NAME).is_file()


def test_failed_build_does_not_publish_partial_output(tmp_path, monkeypatch):
    def boom(passages, config, output_dir):
        raise RuntimeError("openie failed")

    monkeypatch.setattr(
        "services.knowledge_service.indexing.builder.build_hipporag_index",
        boom,
    )
    output_dir = tmp_path / "failed"
    with pytest.raises(RuntimeError, match="openie failed"):
        build_index([parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")], CONFIG, output_dir)
    assert not output_dir.exists() or not any(output_dir.iterdir())
