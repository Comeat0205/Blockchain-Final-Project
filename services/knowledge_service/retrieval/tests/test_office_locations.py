"""Offline regression tests for course ownership and office location paths."""

import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from experiments.evaluation.dataset_loader import load_dataset
from services.knowledge_service.retrieval import client
from services.knowledge_service.retrieval.chains import office_plan, resolve
from services.knowledge_service.retrieval.strategy import REVIEW_PATH, Retrieval
from services.knowledge_service.retrieval.tests.test_generation import CONFIG, verified


@pytest.fixture(scope="module")
def dataset():
    return load_dataset(Path(__file__).resolve().parents[4] / "datasets/versioned")


@pytest.mark.parametrize("case_id", [
    "office-initial",
    "office-distractor",
    "office-new-owner",
    "office-old-source-updated",
    "office-latest",
    "office-before-second-hop",
])
def test_office_snapshot(dataset, case_id, monkeypatch):
    case = next(row for row in dataset.cases if row["case_id"] == case_id)
    revision = dataset.revision(case)
    items = [
        verified(doc["doc_id"], doc["content"], doc["version"], revision)
        for doc in dataset.documents(revision)
    ]
    question = case["question"]
    plan = office_plan(question, [item.chunk.text for item in items])
    result = resolve(question, items, plan)
    review = Mock(return_value='{"supported":true}')
    monkeypatch.setattr(client, "complete", review)
    draft = Retrieval(CONFIG).generate_answer(question, items, CONFIG, max_citations=2)
    if case["expected_status"] == "insufficient_evidence":
        assert result.status == "insufficient"
        assert not draft.text and not draft.cited_chunk_ids
        review.assert_not_called()
        return

    assert result.status == "complete", result.missing
    first, second = result.path.hops
    assert first.target == second.subject
    assert second.target in case["gold_answers"]
    assert second.quote.endswith(second.target)
    assert draft.text == second.target + "[1][2]"
    expected = [(key["doc_id"], key["version"]) for key in case["gold_versions"]]
    assert [(h.ref.key.doc_id, h.ref.key.version) for h in result.path.hops] == expected
    assert draft.cited_chunk_ids == result.path.ids
    review.assert_called_once()
    assert review.call_args.args[1] == REVIEW_PATH
    assert json.loads(review.call_args.args[2])["chain"][1]["target"] == second.target


@pytest.mark.parametrize("location", [
    "A楼", "科研楼", "北楼809室", "综合楼1205", "3号楼B207室", "信息楼 402A室",
    "教学楼2-105室", "607室",
])
def test_preserve_location_span(location):
    question = "图形学课程的负责学院办公室在哪？"
    text = f"美术学院办公室位于{location}。"
    plan = json.loads(office_plan(question, [text]))
    fact, = plan["facts"]
    assert fact["target"] == location
    assert fact["quote"] == text[:-1]


@pytest.mark.parametrize("location", ["东楼301室旁边", "东楼A室", "东楼1至3室", "东楼301室或302室", "东楼301室或西楼202室", "待定"])
def test_do_not_extract_partial_or_ambiguous_room(location):
    plan = office_plan("数学课程负责学院办公室在哪里？", [f"理学院办公室位于{location}。"])
    assert not json.loads(plan)["facts"]
