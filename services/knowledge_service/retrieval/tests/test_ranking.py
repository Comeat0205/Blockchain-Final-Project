from unittest.mock import Mock

import pytest

from contracts.models import (
    Chunk, EvidenceRef, IndexManifest, RankedChunk, VersionDigest, VersionKey,
)
from services.knowledge_service.retrieval.api import retrieve_evidence


def ranked(doc, score, version=1, text="same"):
    key = VersionKey(doc, version)
    ref = EvidenceRef(f"{doc}:v{version}:b0-4", key, 0, 4, "a" * 64)
    return RankedChunk(Chunk(ref, text), score)


def view(*rows):
    index = Mock()
    versions = tuple(VersionDigest(key, "a" * 64) for key in {r.chunk.ref.key for r in rows})
    index.manifest = IndexManifest("test", "config", versions)
    index.rank.return_value = rows
    return index


def test_best_score_tie_break_and_independent_sources():
    index = view(ranked("b", -2), ranked("a", 3), ranked("b", 3), ranked("c", 1))
    result = retrieve_evidence("Q", index, limit=2)
    index.rank.assert_called_once_with("Q", limit=2)
    assert [(r.chunk.ref.key.doc_id, r.score) for r in result] == [("a", 3), ("b", 3)]


def test_revision_isolation_and_empty_view():
    for version in (1, 2, 1):
        index = view(ranked("a", -1, version))
        assert retrieve_evidence("Q", index, limit=100)[0].chunk.ref.key.version == version
    empty = view()
    assert retrieve_evidence("Q", empty, limit=1) == []
    empty.rank.assert_not_called()


@pytest.mark.parametrize("limit", [0, True, 101, 1.5])
def test_bad_limit(limit):
    with pytest.raises(ValueError):
        retrieve_evidence("Q", view(), limit=limit)


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -float("inf")])
def test_bad_score(score):
    with pytest.raises(ValueError):
        retrieve_evidence("Q", view(ranked("a", score)), limit=10)


def test_inconsistent_index():
    index = view(ranked("a", 1))
    index.rank.return_value = [ranked("a", 1, 2)]
    with pytest.raises(ValueError):
        retrieve_evidence("Q", index, limit=10)
    with pytest.raises(ValueError):
        retrieve_evidence("Q", view(ranked("a", 1), ranked("a", 2, text="diff")), limit=10)
