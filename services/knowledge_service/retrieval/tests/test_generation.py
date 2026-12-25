import json
from unittest.mock import Mock
from hashlib import sha256

import pytest

from contracts.models import (
    HippoRagConfig, AnswerDraft, Chunk, EvidenceRef, Source, VerifiedEvidence, VersionKey, VersionRecord,
)
from services.knowledge_service.retrieval import api, client, generation as gen


def verified(doc, text, version=1, revision=4):
    raw = text.encode()
    digest = sha256(raw).hexdigest()
    key = VersionKey(doc, version)
    ref = EvidenceRef(f"{doc}:v{version}:b0-{len(raw)}", key, 0, len(raw), digest)
    record = VersionRecord(key, digest, Source(doc, None), version - 1 or None, (), version, None)
    return VerifiedEvidence(Chunk(ref, text), record, revision, "mock")


def response(text, *sources):
    return json.dumps({"status": "supported", "claims": [{
        "text": text, "sources": [{"id": i, "quote": q} for i, q in sources],
    }]})


def test_multihop_numbering():
    a = verified("A", "区块链课程由计算机学院负责。", 2)
    c = verified("C", "计算机学院办公室位于B楼。")
    other = verified("B", "软件学院办公室位于A楼。")
    items = gen.prepare([c, other, a, a])
    body = json.loads(gen.prompt("在哪里？", items))
    assert [e["chunk_id"] for e in body["evidence"]] == [x.chunk.ref.chunk_id for x in items]
    raw = response("B楼。", (3, a.chunk.text), (1, c.chunk.text), (1, "B楼"))
    assert gen.parse_answer(raw, items) == AnswerDraft(
        "B楼。[1][2]", (a.chunk.ref.chunk_id, c.chunk.ref.chunk_id)
    )


@pytest.mark.parametrize("raw", [
    "", "bad json", "null", '{"status":"insufficient"}', response("周五"),
    response(" ", (1, "周五")), response("周五[9]", (1, "周五")),
    response("周五", (1, "周五"), (2, "周日")), response("周五", (0, "周五")),
    response("周五", (True, "周五")), response("周五", (1, "周一")),
    response("周五", (1, "")),
])
def test_invalid_draft_abstains(raw):
    assert gen.parse_answer(raw, [verified("A", "周五")]) == AnswerDraft(None, ())


def test_reject_unverified_or_inconsistent_inputs():
    item = verified("A", "旧版")
    with pytest.raises(TypeError):
        gen.prepare([item.chunk])
    with pytest.raises(ValueError):
        gen.prepare([item, verified("B", "新", revision=3)])
    with pytest.raises(ValueError):
        gen.prepare([item, verified("A", "新", version=2)])


def test_review_uses_only_cited_evidence(monkeypatch):


    a, b = verified("A", "课程由软件学院负责"), verified("B", "软件学院在A楼")
    fake = Mock(side_effect=[response("A楼", (2, "A楼")), '{"supported":false}'])
    monkeypatch.setattr(api.client, "complete", fake)
    assert api.generate_answer("课程负责学院在哪里？", [a, b], CONFIG) == gen.ABSTAIN
    review = json.loads(fake.call_args.args[2])
    assert review["answer"] == "A楼[1]"
    assert [e["chunk_id"] for e in review["evidence"]] == [b.chunk.ref.chunk_id]


CONFIG = HippoRagConfig("test", "utf8-v1", "gpt-4o-mini", "text-embedding-3-small")


def test_no_evidence_or_invalid_citation_skips_calls(monkeypatch):

    fake = Mock(return_value=response("周五", (9, "周五")))
    monkeypatch.setattr(client, "complete", fake)
    assert api.generate_answer("Q", [], CONFIG) == gen.ABSTAIN
    fake.assert_not_called()
    assert api.generate_answer("Q", [verified("A", "周五")], CONFIG) == gen.ABSTAIN
    assert fake.call_count == 1


def test_dependency_failure_propagates(monkeypatch):

    monkeypatch.setattr(client, "complete", Mock(side_effect=client.ModelUnavailable()))
    with pytest.raises(client.ModelUnavailable):
        api.generate_answer("Q", [verified("A", "周五")], CONFIG)


@pytest.mark.parametrize("review", ['{"supported":"true"}', '[]', 'bad', '{"supported":1}'])
def test_review_fails_closed(review):
    assert not gen.approved(review)
