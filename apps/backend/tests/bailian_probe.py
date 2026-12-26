"""Opt-in checks for Bailian Chat Completions and Embeddings, without Fabric."""

import argparse
import logging
from math import isfinite

from apps.backend.bailian_config import bailian_api_key, load_bailian_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", choices=("chat", "embeddings"))
    endpoint = parser.parse_args().endpoint
    try:
        config, _ = load_bailian_settings()
        key = bailian_api_key()
    except (OSError, ValueError, TypeError):
        raise SystemExit("Set TRACERAG_HIPPO_CONFIG and the Bailian OPENAI_API_KEY before running the probe.") from None

    logging.disable(logging.CRITICAL)
    from openai import OpenAI, OpenAIError

    try:
        base_url = config.llm_base_url if endpoint == "chat" else config.embedding_base_url
        with OpenAI(api_key=key, base_url=base_url, timeout=20.0, max_retries=0) as client:
            if endpoint == "chat":
                reply = client.chat.completions.create(
                    model=config.llm_model, messages=[{"role": "user", "content": "请只回复：你好。"}],
                    max_tokens=32, temperature=0,
                )
                if (not reply.choices or not (reply.choices[0].message.content or "").strip()
                        or reply.usage is None):
                    raise SystemExit("Chat Completions returned no usable answer or usage.")
                print("Bailian Chat Completions passed.")
            else:
                reply = client.embeddings.create(
                    model=config.embedding_model, input=["课程实验"], encoding_format="float",
                )
                vector = reply.data[0].embedding if reply.data else []
                if len(reply.data) != 1 or not vector or not all(map(isfinite, vector)) or reply.usage is None:
                    raise SystemExit("Embeddings returned no usable vector or usage.")
                if config.embedding_model == "qwen3.7-text-embedding" and len(vector) != 1024:
                    raise SystemExit(f"Unexpected embedding dimension: {len(vector)} (expected 1024).")
                print(f"Bailian Embeddings passed. Vector dimensions: {len(vector)}.")
    except OpenAIError as exc:
        status = getattr(exc, "status_code", None)
        detail = f"HTTP {status}" if isinstance(status, int) else "SDK or transport error"
        raise SystemExit(f"Bailian {endpoint} probe failed ({detail}).") from None


if __name__ == "__main__":
    main()
