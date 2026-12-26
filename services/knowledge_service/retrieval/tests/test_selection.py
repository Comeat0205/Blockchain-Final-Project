import pytest

from contracts.models import CandidateEvidence, Chunk, EvidenceRef, VersionKey
from services.knowledge_service.retrieval.selection import reorder


def candidates(texts):
    return [CandidateEvidence(Chunk(EvidenceRef(str(i), VersionKey(str(i), 1), 0,
                                              len(t.encode()), "a"*64), t), 8.0-i)
            for i, t in enumerate(texts)]


def test_office_bridge_beats_duplicate_and_distractor():
    rows = candidates(["区块链课程由软件学院负责。", "软件学院负责区块链课程的教学工作。",
                       "区块链课程属于软件学院管理。", "计算机学院办公室位于B楼。",
                       "软件学院办公室位于A楼。"])
    selected = reorder("区块链课程负责学院的办公室在哪里？", rows, "coverage")
    assert selected[:2] == [rows[0], rows[4]]
    assert set(selected) == set(rows)


@pytest.mark.parametrize("mode", ["mmr", "coverage"])
def test_empty_duplicates_and_stable_order(mode):
    assert reorder("Q", [], mode) == []
    rows = candidates(["甲乙", "甲乙", "丙丁"])
    assert reorder("甲乙", rows, mode) == [rows[0], rows[2], rows[1]]
    assert reorder("?", candidates(["", ""]), mode) == candidates(["", ""])
