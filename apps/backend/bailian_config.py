"""Validate the explicit Bailian configuration before starting real HippoRAG."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from contracts.models import HippoRagConfig

from .mock_app import load_local_settings


def load_bailian_settings() -> tuple[HippoRagConfig, Path]:
    if not os.environ.get("TRACERAG_HIPPO_CONFIG"):
        raise ValueError("Set TRACERAG_HIPPO_CONFIG to a local Bailian configuration file.")
    config, runtime_dir = load_local_settings()
    for address in (config.llm_base_url, config.embedding_base_url):
        url = urlsplit(address or "")
        host = url.hostname or ""
        allowed = host in ("dashscope.aliyuncs.com", "dashscope-intl.aliyuncs.com") or host.endswith(
            ".maas.aliyuncs.com"
        )
        if host.startswith("your-workspace-id."):
            raise ValueError("Replace the example workspace ID with the Bailian workspace from your console.")
        if (
            url.scheme != "https" or not allowed or url.username or url.password
            or url.query or url.fragment or url.path.rstrip("/") != "/compatible-mode/v1"
        ):
            raise ValueError("Both Base URLs must use an Aliyun Bailian HTTPS compatible-mode/v1 endpoint.")
    return config, runtime_dir


def bailian_api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise ValueError("Set the Bailian API Key in this session's OPENAI_API_KEY environment variable.")
    return key
