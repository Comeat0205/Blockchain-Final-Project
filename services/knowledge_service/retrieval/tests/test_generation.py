import json
from hashlib import sha256

import pytest

from contracts.models import (
    AnswerDraft, Chunk, EvidenceRef, Source, VerifiedEvidence, VersionKey, VersionRecord,
)
from services.knowledge_service.retrieval import generation as gen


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
