"""Stable index and config identities for one snapshot view."""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Sequence

from contracts.models import HippoRagConfig, VersionDigest

from .parser import CHUNK_OVERLAP, CHUNK_SIZE, PARSER_VERSION, validate_config, validate_version_key

PINNED_UPSTREAM_REVISION = "d5c8329422e0a0b834a15874545cb6a74b4f9b26"
CONTENT_HASH_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def canonical_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sorted_versions(versions: Sequence[VersionDigest]) -> tuple[VersionDigest, ...]:
    return tuple(sorted(versions, key=lambda item: (item.key.doc_id, item.key.version)))


def validate_versions(versions: Sequence[VersionDigest]) -> tuple[VersionDigest, ...]:
    if not isinstance(versions, Sequence) or isinstance(versions, (str, bytes)):
        raise TypeError("versions must be a sequence of VersionDigest")

    seen_docs: set[str] = set()
    ordered: list[VersionDigest] = []
    for item in versions:
        if not isinstance(item, VersionDigest):
            raise TypeError("versions must contain VersionDigest values")
        validate_version_key(item.key)
        if not isinstance(item.content_hash, str) or CONTENT_HASH_PATTERN.fullmatch(item.content_hash) is None:
            raise ValueError("content_hash must be a lowercase SHA-256 hex digest")
        if item.key.doc_id in seen_docs:
            raise ValueError(f"multiple versions of {item.key.doc_id} cannot share one index")
        seen_docs.add(item.key.doc_id)
        ordered.append(item)
    return sorted_versions(ordered)


def config_payload(config: HippoRagConfig) -> dict[str, Any]:
    validate_config(config)
    if config.upstream_revision != PINNED_UPSTREAM_REVISION:
        raise ValueError(f"upstream_revision must be {PINNED_UPSTREAM_REVISION}")
    return {
        "upstream_revision": config.upstream_revision,
        "parser_version": config.parser_version or PARSER_VERSION,
        "llm_model": config.llm_model,
        "embedding_model": config.embedding_model,
        "llm_base_url": config.llm_base_url,
        "embedding_base_url": config.embedding_base_url,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
    }


def compute_config_id(config: HippoRagConfig) -> str:
    return sha256_text(canonical_json(config_payload(config)))


def compute_index_id(versions: Sequence[VersionDigest], config: HippoRagConfig) -> str:
    payload = {
        "versions": [
            {
                "doc_id": item.key.doc_id,
                "version": item.key.version,
                "content_hash": item.content_hash,
            }
            for item in validate_versions(versions)
        ],
        "config": config_payload(config),
    }
    return sha256_text(canonical_json(payload))
