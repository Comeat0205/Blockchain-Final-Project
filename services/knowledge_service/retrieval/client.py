"""OpenAI-compatible JSON generation. Imported lazily for offline contract tests."""

from contracts.models import HippoRagConfig


class ModelUnavailable(ConnectionError):
    """Backend maps this dependency failure to HTTP 503."""


def complete(config: HippoRagConfig, system: str, user: str) -> str:
    try:
        from openai import OpenAI, OpenAIError
    except ImportError as exc:
        raise ModelUnavailable("OpenAI SDK is missing") from exc
    try:
        with OpenAI(base_url=config.llm_base_url, timeout=30.0, max_retries=0) as client:
            result = client.chat.completions.create(
                model=config.llm_model,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            )
    except (OpenAIError, ValueError) as exc:
        raise ModelUnavailable("generation service unavailable") from exc
    if not result.choices:
        raise ModelUnavailable("missing completion choices")
    choice = result.choices[0]
    if choice.finish_reason != "stop":
        return ""
    return choice.message.content or ""
