import json
from dataclasses import replace
from unittest.mock import Mock

import pytest

from services.knowledge_service.retrieval import client, generation
from services.knowledge_service.retrieval.chains import office_plan, resolve
from services.knowledge_service.retrieval.strategy import Retrieval
from services.knowledge_service.retrieval.tests.test_generation import CONFIG, verified

Q = "区块链课程负责学院的办公室在哪里？"
A = "区块链课程由软件学院负责。"
B = "软件学院办公室位于A楼。"
C = "计算机学院办公室位于B楼。"
YES = '{"supported":true}'


def check(items, previous=None):
    return resolve(Q, items, office_plan(Q, [i.chunk.text for i in items]), previous)


def test_replay_replacement_change_and_revocation():
    old = check([verified("a", A), verified("b", B)]).path
    b = verified("b", B, revision=5)
    assert check([verified("a", A, revision=5), b], old).status == "valid"
    assert check([b], old).status == "insufficient"
    recovered = check([verified("d", A, revision=5), b], old)
    assert recovered.status == "recoverable"
    assert recovered.path.ids[0].startswith("d:")
    changed = check([verified("a", "区块链课程改由计算机学院负责。", 2, 5),
                     b, verified("c", C, revision=5)], old)
    assert changed.status == "changed" and changed.path.answer == "B楼"


@pytest.mark.parametrize("texts,status", [
    ([A, C], "insufficient"), ([B], "insufficient"), ([A], "insufficient"),
    ([A, B, "软件学院办公室位于B楼。"], "conflict"),
    ([A, "软件学院办公室计划迁往A楼。"], "insufficient"),
])
def test_missing_or_ambiguous(texts, status):
    assert check([verified(str(n), t) for n, t in enumerate(texts)]).status == status


def test_model_extracted_three_hops_and_review(monkeypatch):
    q = "启明星奖学金设立方的出资公司总部在哪里？"
    facts = [("启明星奖学金", "设立方", "启明基金会"), ("启明基金会", "出资方", "远航公司"),
             ("远航公司", "总部", "上海")]
    items = [verified(str(i), "".join(f)) for i, f in enumerate(facts)]
    data = dict(kind="chain", root=facts[0][0], steps=[f[1] for f in facts], facts=[
        dict(id=i+1, subject=a, relation=r, target=b, quote=a+r+b)
        for i, (a, r, b) in enumerate(facts)])
    mock = Mock(side_effect=[json.dumps(data), YES, json.dumps(data), '{"supported":false}'])
    monkeypatch.setattr(client, "complete", mock)
    service = Retrieval(CONFIG)
    draft = service.generate_answer(q, items, CONFIG)
    assert draft.text == "上海[1][2][3]"
    assert draft.cited_chunk_ids == tuple(i.chunk.ref.chunk_id for i in items)
    assert service.generate_answer(q, items, CONFIG) == generation.ABSTAIN
    data["facts"][1]["quote"] = "不存在的关系"
    assert resolve(q, items, json.dumps(data)).status == "invalid"


def test_snapshot_and_budget(monkeypatch):
    monkeypatch.setattr(client, "complete", Mock(return_value=YES))
    items = [verified("a", A), verified("b", B)]
    with pytest.raises(ValueError):
        check([items[0], replace(items[1], ledger_revision=3)])
    service = Retrieval(CONFIG)
    assert service.generate_answer(Q, items, CONFIG, max_citations=1) == generation.ABSTAIN
    assert service.generate_answer(Q, [verified("a", A+B)], CONFIG, max_citations=1).text == "A楼[1]"


def test_choose_one_source_covering_both_hops(monkeypatch):
    monkeypatch.setattr(client, "complete", Mock(return_value=YES))
    both = verified("both", A+B)
    result = Retrieval(CONFIG).generate_answer(
        Q, [verified("a", A), verified("b", B), both], CONFIG, max_citations=1)
    assert result.cited_chunk_ids == (both.chunk.ref.chunk_id,)


def test_dependent_copy_cannot_replace_missing_old_proof():
    old = check([verified("a", A), verified("b", B)]).path
    copied = verified("d", A, revision=5)
    dependent = replace(copied, record=replace(copied.record, depends_on=(old.hops[0].ref.key,)))
    assert check([dependent, verified("b", B, revision=5)], old).status == "insufficient"


@pytest.mark.parametrize("mode", ["baseline", "mmr", "coverage", "verify", "full"])
def test_mode_selection_preserves_single_hop(mode, monkeypatch):
    from services.knowledge_service.retrieval.tests.test_generation import response
    replies = [response("周五", (1, "周五")), YES]
    if mode in {"verify", "full"}:
        replies.insert(0, '{"kind":"other"}')
    monkeypatch.setattr(client, "complete", Mock(side_effect=replies))
    result = Retrieval(CONFIG, mode).generate_answer("什么时候交？", [verified("a", "周五")], CONFIG)
    assert result.text == "周五[1]"


def test_recovery_review_never_sends_old_text(monkeypatch):
    old = check([verified("a", A), verified("b", B)]).path
    review = Mock(return_value=YES)
    monkeypatch.setattr(client, "complete", review)
    result = Retrieval(CONFIG).audit(Q, [verified("a", "区块链课程改由计算机学院负责。", 2, 5),
                                        verified("c", C, revision=5)], old)
    assert result.status == "changed"
    assert "软件学院" not in review.call_args.args[2]
    assert "a:v1" not in review.call_args.args[2]
