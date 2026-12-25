"""B implements the single HippoRAG index adapter behind this entry point."""

from pathlib import Path
from typing import Sequence

from contracts.models import (
    HippoRagConfig, IndexManifest, ParsedDocument, SharedIndex, VersionDigest, VersionKey,
)

from .identity import compute_config_id as compute_shared_config_id
from .identity import compute_index_id as compute_shared_index_id
from .parser import parse_document as parse_utf8_document


def parse_document(key: VersionKey, raw: bytes, config: HippoRagConfig) -> ParsedDocument:
    return parse_utf8_document(key, raw, config)


def compute_config_id(config: HippoRagConfig) -> str:
    return compute_shared_config_id(config)


def compute_index_id(versions: Sequence[VersionDigest], config: HippoRagConfig) -> str:
    return compute_shared_index_id(versions, config)


def build_index(
    documents: Sequence[ParsedDocument], config: HippoRagConfig, output_dir: Path
) -> IndexManifest:
    from .builder import build_index as build_snapshot_index

    return build_snapshot_index(documents, config, output_dir)


def load_index(index_dir: Path, config: HippoRagConfig) -> SharedIndex:
    from .loader import load_index as load_snapshot_index

    return load_snapshot_index(index_dir, config)
