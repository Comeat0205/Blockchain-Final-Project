"""First-hop entity boundaries in model-generated paths."""

import json
from unittest.mock import Mock

import pytest

from services.knowledge_service.retrieval import client, generation
from services.knowledge_service.retrieval.chains import resolve
from services.knowledge_service.retrieval.strategy import Retrieval
from services.knowledge_service.retrieval.tests.test_generation import CONFIG, verified


def example(subject="星海论坛", root="星海论坛主办方", quote="星海论坛由远山协会主办。"):
    question = f"{root}的注册地在哪里？"
    texts = [quote, "远山协会注册地为苏州。"]
    items = [verified(str(i), text) for i, text in enumerate(texts)]
    data = dict(kind="chain", root=root, steps=["主办方", "注册地"], facts=[
        dict(id=1, subject=subject, relation="主办方", target="远山协会", quote=quote),
        dict(id=2, subject="远山协会", relation="注册地", target="苏州", quote=texts[1]),
    ])
    return question, items, data


@pytest.mark.parametrize("root", ["星海论坛主办方", "星海论坛的主办方"])
@pytest.mark.parametrize("merged", [False, True])
def test_relation_in_root_or_both_fields(root, merged):
    q, items, data = example(root if merged else "星海论坛", root)
    result = resolve(q, items, json.dumps(data))
    assert result.status == "complete"
    assert result.path.hops[0].subject == "星海论坛"
    assert result.path.answer == "苏州"
    assert result.path.ids == tuple(item.chunk.ref.chunk_id for item in items)
    assert resolve(q, items, json.dumps(data), result.path).status == "valid"


def test_repaired_chain_still_needs_review(monkeypatch):
    q, items, data = example("星海论坛主办方")
    review = Mock(side_effect=[json.dumps(data), '{"supported":false}'])
    monkeypatch.setattr(client, "complete", review)
    assert Retrieval(CONFIG).generate_answer(q, items, CONFIG) == generation.ABSTAIN
    assert json.loads(review.call_args.args[2])["chain"][0]["subject"] == "星海论坛"


@pytest.mark.parametrize("subject,quote", [
    ("星海论坛主办方", "星海论坛分会由远山协会主办。"),
    ("星海论坛主办方", "星海论坛拟将主办权交给远山协会。"),
    ("星海论坛主办方", "另一论坛由远山协会主办。"),
])
def test_no_prefix_guess_or_unsupported_fact(subject, quote):
    q, items, data = example(subject, quote=quote)
    assert resolve(q, items, json.dumps(data)).path is None


def test_repair_does_not_hide_conflicts_or_missing_links():
    q, items, data = example()
    assert resolve(q, items, json.dumps(dict(data, facts=data["facts"][:1]))).path is None
    other = "星海论坛由南山协会主办。"
    data["facts"].append(dict(data["facts"][0], id=3, quote=other, target="南山协会"))
    assert resolve(q, items + [verified("x", other)], json.dumps(data)).status == "conflict"


def test_keep_explicit_full_subject():
    name = "星海论坛主办方"
    q, items, data = example(name, quote=f"{name}由远山协会主办。")
    result = resolve(q, items, json.dumps(data))
    assert result.path.hops[0].subject == name


def test_another_relation_and_untrusted_quote():
    question = "新港剧院的运营方注册地在哪？"
    texts = ["新港剧院由海星公司运营。", "海星公司注册地为杭州。"]
    items = [verified(str(i), text) for i, text in enumerate(texts)]
    data = dict(kind="chain", root="新港剧院的运营方", steps=["运营方", "注册地"], facts=[
        dict(id=1, subject="新港剧院的运营方", relation="运营方", target="海星公司", quote=texts[0]),
        dict(id=2, subject="海星公司", relation="注册地", target="杭州", quote=texts[1]),
    ])
    assert resolve(question, items, json.dumps(data)).path.answer == "杭州"
    data["facts"][0]["quote"] = "新港剧院由海星公司独家运营。"
    assert resolve(question, items, json.dumps(data)).status == "invalid"
