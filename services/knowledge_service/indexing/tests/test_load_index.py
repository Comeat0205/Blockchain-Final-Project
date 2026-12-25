import json
from pathlib import Path

import pytest

from contracts.models import HippoRagConfig, VersionDigest, VersionKey
from services.knowledge_service.indexing.api import (
    build_index,
    compute_config_id,
    compute_index_id,
    load_index,
    parse_document,
)
from services.knowledge_service.indexing.mapping import hipporag_chunk_id
from services.knowledge_service.indexing.store import MANIFEST_NAME, SOURCE_MAP_NAME, read_json, write_json
from services.knowledge_service.indexing.tests.test_build_index import CONFIG, fake_hipporag_build, parse

BAILIAN_CONFIG = HippoRagConfig(
    "d5c8329422e0a0b834a15874545cb6a74b4f9b26",
    "utf8-v1",
    "qwen-flash",
    "qwen3.7-text-embedding",
)


def fake_open_hipporag_index(save_dir, config):
    passages = json.loads((Path(save_dir) / "indexed_passages.json").read_text(encoding="utf-8"))
    return {"passages": passages, "config": config}


def fake_retrieve_passages(rag, question, limit):
    passages = list(rag["passages"])
    ranked = []
    for index, text in enumerate(passages[:limit]):
        ranked.append((text, float(len(passages) - index)))
    return ranked


@pytest.fixture
def mocked_runtime(monkeypatch):
    monkeypatch.setattr(
        "services.knowledge_service.indexing.builder.build_hipporag_index",
        fake_hipporag_build,
    )
    monkeypatch.setattr(
        "services.knowledge_service.indexing.loader.open_hipporag_index",
        fake_open_hipporag_index,
    )
    monkeypatch.setattr(
        "services.knowledge_service.indexing.loader.retrieve_passages",
        fake_retrieve_passages,
    )


def test_compute_index_id_is_stable_and_exported():
    first = parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")
    second = parse("doc-b", 1, "A 类奖学金由学生事务中心负责管理。")
    left = compute_index_id([first.digest, second.digest], CONFIG)
    right = compute_index_id([second.digest, first.digest], CONFIG)
    assert left == right
    assert compute_config_id(CONFIG) == compute_config_id(CONFIG)
    changed_hash = VersionDigest(first.digest.key, "0" * 64)
    assert compute_index_id([changed_hash, second.digest], CONFIG) != left
    assert compute_index_id([first.digest, second.digest], BAILIAN_CONFIG) != left


def test_compute_index_id_rejects_two_versions_of_one_document():
    versions = [
        VersionDigest(VersionKey("course-notice", 1), "a" * 64),
        VersionDigest(VersionKey("course-notice", 2), "b" * 64),
    ]
    with pytest.raises(ValueError, match="multiple versions"):
        compute_index_id(versions, CONFIG)


def test_load_index_reuses_published_manifest(tmp_path, mocked_runtime):
    documents = [
        parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。"),
        parse("doc-b", 1, "A 类奖学金由学生事务中心负责管理。"),
    ]
    output_dir = tmp_path / "index"
    built = build_index(documents, CONFIG, output_dir)
    loaded = load_index(output_dir, CONFIG)

    assert loaded.manifest == built
    assert loaded.manifest.index_id == compute_index_id(built.versions, CONFIG)
    assert loaded.manifest.config_id == compute_config_id(CONFIG)


def test_rank_expands_duplicate_sources_inside_one_snapshot(tmp_path, mocked_runtime):
    text = "学生事务中心负责审核奖学金申请材料。"
    documents = [parse("doc-a", 1, text), parse("doc-b", 1, text)]
    output_dir = tmp_path / "dup"
    build_index(documents, CONFIG, output_dir)
    loaded = load_index(output_dir, CONFIG)

    ranked = loaded.rank("哪个部门审核材料？", limit=5)
    assert [item.chunk.ref.chunk_id for item in ranked] == ["doc-a:v1:b0-54", "doc-b:v1:b0-54"]
    assert {item.chunk.ref.key.doc_id for item in ranked} == {"doc-a", "doc-b"}
    assert all(item.chunk.text == text for item in ranked)
    assert ranked[0].score == ranked[1].score


def test_snapshot_indexes_stay_isolated(tmp_path, mocked_runtime):
    v1_dir = tmp_path / "v1"
    v2_dir = tmp_path / "v2"
    build_index([parse("course-notice", 1, "课程实验提交窗口为周五。")], CONFIG, v1_dir)
    build_index([parse("course-notice", 2, "课程实验提交窗口为周日。")], CONFIG, v2_dir)

    v1 = load_index(v1_dir, CONFIG)
    v2 = load_index(v2_dir, CONFIG)
    v1_ranked = v1.rank("哪一天提交？", limit=5)
    v2_ranked = v2.rank("哪一天提交？", limit=5)

    assert [item.chunk.ref.key.version for item in v1_ranked] == [1]
    assert [item.chunk.ref.key.version for item in v2_ranked] == [2]
    assert v1.manifest.index_id != v2.manifest.index_id
    assert v1_ranked[0].chunk.text == "课程实验提交窗口为周五。"
    assert v2_ranked[0].chunk.text == "课程实验提交窗口为周日。"


def test_empty_snapshot_loads_and_ranks_nothing(tmp_path, mocked_runtime):
    output_dir = tmp_path / "empty"
    built = build_index([], CONFIG, output_dir)
    loaded = load_index(output_dir, CONFIG)
    assert loaded.manifest == built
    assert loaded.rank("任意问题", limit=3) == []


def test_load_rejects_config_mismatch_and_missing_artifacts(tmp_path, mocked_runtime):
    output_dir = tmp_path / "index"
    build_index([parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")], CONFIG, output_dir)

    with pytest.raises(ValueError, match="config"):
        load_index(output_dir, BAILIAN_CONFIG)

    graph = output_dir / "hipporag" / "gpt-4o-mini_text-embedding-3-small" / "graph.pickle"
    graph.unlink()
    with pytest.raises(FileNotFoundError, match="graph.pickle"):
        load_index(output_dir, CONFIG)


def test_load_rejects_tampered_manifest_or_foreign_chunk(tmp_path, mocked_runtime):
    output_dir = tmp_path / "index"
    build_index([parse("course-notice", 1, "课程实验提交窗口为周五。")], CONFIG, output_dir)

    manifest = read_json(output_dir / MANIFEST_NAME)
    manifest["index_id"] = "0" * 64
    write_json(output_dir / MANIFEST_NAME, manifest)
    with pytest.raises(ValueError, match="index_id"):
        load_index(output_dir, CONFIG)

    manifest["index_id"] = compute_index_id(
        [VersionDigest(VersionKey("course-notice", 1), manifest["versions"][0]["content_hash"])],
        CONFIG,
    )
    write_json(output_dir / MANIFEST_NAME, manifest)

    source_map = read_json(output_dir / SOURCE_MAP_NAME)
    foreign = parse_document(
        VersionKey("course-notice", 2),
        "课程实验提交窗口为周日。".encode("utf-8"),
        CONFIG,
    ).chunks[0]
    source_map["chunks"].append(
        {
            "chunk_id": foreign.ref.chunk_id,
            "doc_id": "course-notice",
            "version": 2,
            "start_byte": foreign.ref.start_byte,
            "end_byte": foreign.ref.end_byte,
            "chunk_hash": foreign.ref.chunk_hash,
            "content_hash": foreign.ref.chunk_hash,
            "text": foreign.text,
            "hipporag_chunk_id": hipporag_chunk_id(foreign.text),
        }
    )
    write_json(output_dir / SOURCE_MAP_NAME, source_map)
    with pytest.raises(ValueError, match="outside the index manifest"):
        load_index(output_dir, CONFIG)


@pytest.mark.parametrize("limit", [0, True, 101, 1.5])
def test_rank_rejects_bad_limit(tmp_path, mocked_runtime, limit):
    output_dir = tmp_path / "index"
    build_index([parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")], CONFIG, output_dir)
    loaded = load_index(output_dir, CONFIG)
    with pytest.raises(ValueError, match="limit"):
        loaded.rank("软件工程属于哪个学院？", limit=limit)
