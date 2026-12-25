"""Run the real SDK against a local in-memory transport. No external requests."""

import json

import pytest

from contracts.models import HippoRagConfig
from services.knowledge_service.retrieval import client


CONFIG = HippoRagConfig("test", "utf8-v1", "gpt-4o-mini", "unused", "https://mock.invalid/v1")


@pytest.mark.parametrize("status", [200, 503, 408])
def test_sdk_transport(monkeypatch, status):
    openai = pytest.importorskip("openai")
    import httpx

    def respond(request):
        assert str(request.url) == "https://mock.invalid/v1/chat/completions"
        body = json.loads(request.content)
        assert body["model"] == CONFIG.llm_model
        assert body["response_format"] == {"type": "json_object"}
        assert body["messages"] == [
            {"role": "system", "content": "rule"}, {"role": "user", "content": "data"}
        ]
        if status == 408:
            raise httpx.ReadTimeout("mock timeout", request=request)
        if status == 503:
            return httpx.Response(503, json={"error": {"message": "mock outage"}})
        return httpx.Response(200, json={
            "id": "mock", "object": "chat.completion", "created": 1, "model": CONFIG.llm_model,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": "{}"}}],
        })

    sdk = openai.OpenAI
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: sdk(
        http_client=httpx.Client(transport=httpx.MockTransport(respond)), **kwargs
    ))
    if status == 200:
        assert client.complete(CONFIG, "rule", "data") == "{}"
    else:
        with pytest.raises(client.ModelUnavailable):
            client.complete(CONFIG, "rule", "data")
