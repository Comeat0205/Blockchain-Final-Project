"""B implements the single HippoRAG index adapter behind this entry point."""

from pathlib import Path
from typing import Sequence

from contracts.models import (
    HippoRagConfig, IndexManifest, ParsedDocument, SharedIndex, VersionKey,
)


def parse_document(key: VersionKey, raw: bytes, config: HippoRagConfig) -> ParsedDocument:
    raise NotImplementedError("B: parse a UTF-8 document into byte-addressed chunks")


def build_index(
    documents: Sequence[ParsedDocument], config: HippoRagConfig, output_dir: Path
) -> IndexManifest:
    raise NotImplementedError("B: build the graph, indexes and manifest for one snapshot")


def load_index(index_dir: Path, config: HippoRagConfig) -> SharedIndex:
    raise NotImplementedError("B: validate the manifest and load a published index")
