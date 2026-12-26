import inspect
from unittest.mock import Mock

import pytest

from contracts.models import AnswerDraft, HippoRagConfig
from services.knowledge_service.retrieval import backend, client


def test_backend_port():
    from apps.backend.ports import CitationGenerator

    signature = inspect.signature(CitationGenerator.generate_answer)
    assert inspect.signature(backend.generate_answer) == signature.replace(
        parameters=list(signature.parameters.values())[1:]
    )
    assert issubclass(client.ModelUnavailable, ConnectionError)


@pytest.mark.parametrize("limit", [0, 21, False, 1.5])
def test_validate_before_call(limit):
    with pytest.raises(ValueError):
        backend.generate_answer("Q", [], HippoRagConfig("", "", "", ""), max_citations=limit)


def test_never_drop_a_required_hop(monkeypatch):
    draft = AnswerDraft("B楼[1][2]", ("A", "C"))
    monkeypatch.setattr(backend.api, "generate_answer", Mock(return_value=draft))
    config = HippoRagConfig("", "", "", "")
    assert backend.generate_answer("Q", [], config, max_citations=1) == AnswerDraft(None, ())
    assert backend.generate_answer("Q", [], config, max_citations=2) == draft
