import pytest

from services.knowledge_service.indexing.api import build_index, load_index
from services.knowledge_service.indexing.hipporag_adapter import hipporag_dir, load_openie_docs
from services.knowledge_service.indexing.store import FACT_SOURCES_NAME, SOURCE_MAP_NAME, read_json
from services.knowledge_service.indexing.tests.test_build_index import CONFIG, parse
from services.knowledge_service.indexing.tests.test_load_index import mocked_runtime

NOTICE_V1 = "课程实验提交窗口为周五。"
NOTICE_V2 = "课程实验提交窗口为周日。"
NOTICE_V3 = "课程实验提交窗口为周一。"
SHARED = "学生事务中心负责审核奖学金申请材料。"
HOP_A1 = "区块链课程由软件学院负责。"
HOP_A2 = "区块链课程由计算机学院负责。"
HOP_B1 = "软件学院办公室位于A楼。"
HOP_C1 = "计算机学院办公室位于B楼。"


def ranked_ids(rows):
    return [item.chunk.ref.chunk_id for item in rows]


def ranked_versions(rows):
    return [(item.chunk.ref.key.doc_id, item.chunk.ref.key.version) for item in rows]


def test_version_switch_revoke_and_republish_stay_in_separate_indexes(tmp_path, mocked_runtime):
    r1_dir = tmp_path / "r1"
    r2_dir = tmp_path / "r2"
    r3_dir = tmp_path / "r3"
    r4_dir = tmp_path / "r4"
    build_index([parse("course-notice", 1, NOTICE_V1)], CONFIG, r1_dir)
    build_index([parse("course-notice", 2, NOTICE_V2)], CONFIG, r2_dir)
    build_index([], CONFIG, r3_dir)
    build_index([parse("course-notice", 3, NOTICE_V3)], CONFIG, r4_dir)

    r1 = load_index(r1_dir, CONFIG)
    r2 = load_index(r2_dir, CONFIG)
    r3 = load_index(r3_dir, CONFIG)
    r4 = load_index(r4_dir, CONFIG)

    assert ranked_ids(r1.rank("课程实验在哪一天提交？", limit=5)) == ["course-notice:v1:b0-36"]
    assert ranked_ids(r2.rank("课程实验在哪一天提交？", limit=5)) == ["course-notice:v2:b0-36"]
    assert r3.rank("课程实验在哪一天提交？", limit=5) == []
    assert ranked_ids(r4.rank("课程实验在哪一天提交？", limit=5)) == ["course-notice:v3:b0-36"]
    assert r1.rank("课程实验在哪一天提交？", limit=5)[0].chunk.text == NOTICE_V1
    assert len({r1.manifest.index_id, r2.manifest.index_id, r3.manifest.index_id, r4.manifest.index_id}) == 4

    r1_openie = [item["passage"] for item in load_openie_docs(hipporag_dir(r1_dir), CONFIG)]
    r2_openie = [item["passage"] for item in load_openie_docs(hipporag_dir(r2_dir), CONFIG)]
    assert r1_openie == [NOTICE_V1]
    assert r2_openie == [NOTICE_V2]


def test_reload_keeps_the_same_snapshot_rank(tmp_path, mocked_runtime):
    output_dir = tmp_path / "reload"
    built = build_index([parse("course-notice", 1, NOTICE_V1)], CONFIG, output_dir)
    first = load_index(output_dir, CONFIG)
    second = load_index(output_dir, CONFIG)

    assert first.manifest == built
    assert second.manifest == built
    assert ranked_ids(first.rank("哪一天提交？", limit=3)) == ranked_ids(second.rank("哪一天提交？", limit=3))
    assert first.rank("哪一天提交？", limit=3)[0].chunk.ref.key.version == 1


def test_revoking_one_duplicate_source_keeps_the_other(tmp_path, mocked_runtime):
    both_dir = tmp_path / "both"
    remain_dir = tmp_path / "remain"
    build_index([parse("doc-a", 1, SHARED), parse("doc-b", 1, SHARED)], CONFIG, both_dir)
    build_index([parse("doc-b", 1, SHARED)], CONFIG, remain_dir)

    both = load_index(both_dir, CONFIG)
    remain = load_index(remain_dir, CONFIG)
    both_rank = both.rank("哪个部门审核材料？", limit=5)
    remain_rank = remain.rank("哪个部门审核材料？", limit=5)

    assert set(ranked_ids(both_rank)) == {"doc-a:v1:b0-54", "doc-b:v1:b0-54"}
    assert ranked_ids(remain_rank) == ["doc-b:v1:b0-54"]
    remain_sources = {
        source["chunk_id"]
        for fact in read_json(remain_dir / FACT_SOURCES_NAME)["facts"]
        for source in fact["sources"]
    }
    assert remain_sources == {"doc-b:v1:b0-54"}
    assert both.manifest.index_id != remain.manifest.index_id


def test_multihop_rank_keeps_current_versions_and_sources(tmp_path, mocked_runtime):
    r3_dir = tmp_path / "hop-r3"
    r4_dir = tmp_path / "hop-r4"
    r5_dir = tmp_path / "hop-r5"
    build_index(
        [parse("doc-a", 1, HOP_A1), parse("doc-b", 1, HOP_B1), parse("doc-c", 1, HOP_C1)],
        CONFIG,
        r3_dir,
    )
    build_index(
        [parse("doc-a", 2, HOP_A2), parse("doc-b", 1, HOP_B1), parse("doc-c", 1, HOP_C1)],
        CONFIG,
        r4_dir,
    )
    build_index([parse("doc-b", 1, HOP_B1), parse("doc-c", 1, HOP_C1)], CONFIG, r5_dir)

    r3 = load_index(r3_dir, CONFIG)
    r4 = load_index(r4_dir, CONFIG)
    r5 = load_index(r5_dir, CONFIG)
    question = "区块链课程负责学院的办公室在哪里？"
    r3_rank = r3.rank(question, limit=5)
    r4_rank = r4.rank(question, limit=5)
    r5_rank = r5.rank(question, limit=5)

    assert ("doc-a", 1) in ranked_versions(r3_rank)
    assert ("doc-b", 1) in ranked_versions(r3_rank)
    assert ("doc-a", 2) not in ranked_versions(r3_rank)
    assert ("doc-a", 2) in ranked_versions(r4_rank)
    assert ("doc-c", 1) in ranked_versions(r4_rank)
    assert ("doc-a", 1) not in ranked_versions(r4_rank)
    assert all(item.chunk.ref.key.doc_id != "doc-a" for item in r5_rank)
    assert all(item.chunk.ref.key in {version.key for version in r3.manifest.versions} for item in r3_rank)

    r3_facts = read_json(r3_dir / FACT_SOURCES_NAME)["facts"]
    r3_sources = {(source["doc_id"], source["version"]) for fact in r3_facts for source in fact["sources"]}
    assert ("doc-a", 1) in r3_sources
    assert ("doc-a", 2) not in r3_sources
    r3_map = read_json(r3_dir / SOURCE_MAP_NAME)
    assert {item["chunk_id"] for item in r3_map["chunks"]} == {
        "doc-a:v1:b0-39",
        "doc-b:v1:b0-34",
        "doc-c:v1:b0-37",
    }


def test_load_and_rank_reject_missing_or_corrupt_artifacts(tmp_path, mocked_runtime):
    output_dir = tmp_path / "index"
    build_index([parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")], CONFIG, output_dir)
    loaded = load_index(output_dir, CONFIG)

    with pytest.raises(FileNotFoundError, match="does not exist"):
        load_index(tmp_path / "missing", CONFIG)
    with pytest.raises(ValueError, match="blank"):
        loaded.rank("   ", limit=3)

    source_map = output_dir / SOURCE_MAP_NAME
    source_map.unlink()
    with pytest.raises(FileNotFoundError, match="source_map.json"):
        load_index(output_dir, CONFIG)


def test_load_rejects_missing_fact_sources_and_vectors(tmp_path, mocked_runtime):
    fact_dir = tmp_path / "facts"
    vector_dir = tmp_path / "vectors"
    document = parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")
    build_index([document], CONFIG, fact_dir)
    build_index([document], CONFIG, vector_dir)

    (fact_dir / FACT_SOURCES_NAME).unlink()
    with pytest.raises(FileNotFoundError, match="fact_sources.json"):
        load_index(fact_dir, CONFIG)

    parquet = vector_dir / "hipporag" / "gpt-4o-mini_text-embedding-3-small" / "chunk_embeddings" / "vdb_chunk.parquet"
    parquet.unlink()
    with pytest.raises(FileNotFoundError, match="vdb_chunk.parquet"):
        load_index(vector_dir, CONFIG)


def test_rebuild_rejects_nonempty_output_dir(tmp_path, mocked_runtime):
    output_dir = tmp_path / "index"
    document = parse("doc-a", 1, "软件工程专业隶属于计算机科学与技术学院。")
    build_index([document], CONFIG, output_dir)
    with pytest.raises(ValueError, match="not empty"):
        build_index([document], CONFIG, output_dir)
