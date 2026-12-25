"""Load a published snapshot index and rank chunks inside that view."""

from __future__ import annotations

from math import isfinite
from pathlib import Path
from typing import Any, Sequence

from contracts.models import (
    HippoRagConfig,
    IndexManifest,
    RankedChunk,
    VersionDigest,
    VersionKey,
)

from .hipporag_adapter import (
    hipporag_dir,
    load_openie_docs,
    open_hipporag_index,
    required_artifacts,
    retrieve_passages,
)
from .identity import compute_config_id, compute_index_id, config_payload, validate_versions
from .mapping import hipporag_chunk_id, validate_source_map
from .parser import validate_config
from .store import (
    CONFIG_NAME,
    FACT_SOURCES_NAME,
    MANIFEST_NAME,
    SOURCE_MAP_NAME,
    read_json,
)

RANK_LIMIT_MIN = 1
RANK_LIMIT_MAX = 100


def manifest_from_payload(payload: Any) -> IndexManifest:
    if not isinstance(payload, dict):
        raise ValueError("manifest.json must be an object")
    versions_payload = payload.get("versions")
    if not isinstance(versions_payload, list):
        raise ValueError("manifest.json is missing versions")
    versions = []
    for item in versions_payload:
        if not isinstance(item, dict):
            raise ValueError("manifest versions must be objects")
        versions.append(
            VersionDigest(
                VersionKey(item.get("doc_id"), item.get("version")),
                item.get("content_hash"),
            )
        )
    ordered = validate_versions(versions)
    index_id = payload.get("index_id")
    config_id = payload.get("config_id")
    if not isinstance(index_id, str) or not index_id:
        raise ValueError("manifest.json is missing index_id")
    if not isinstance(config_id, str) or not config_id:
        raise ValueError("manifest.json is missing config_id")
    return IndexManifest(index_id=index_id, config_id=config_id, versions=ordered)


def require_file(path: Path) -> Path:
    if not path.is_file():
        raise FileNotFoundError(f"index artifact missing: {path}")
    return path


def validate_fact_sources(payload: Any, source_map: dict[str, Any], versions: Sequence[VersionDigest]) -> None:
    if not isinstance(payload, dict) or not isinstance(payload.get("facts"), list):
        raise ValueError("fact_sources.json must contain a facts list")
    allowed = {(item.key.doc_id, item.key.version) for item in versions}
    chunks_by_id = source_map["chunks_by_id"]
    for fact in payload["facts"]:
        if not isinstance(fact, dict) or not isinstance(fact.get("sources"), list):
            raise ValueError("fact_sources.json contains an invalid fact")
        for source in fact["sources"]:
            if not isinstance(source, dict):
                raise ValueError("fact source must be an object")
            chunk_id = source.get("chunk_id")
            record = chunks_by_id.get(chunk_id)
            if record is None:
                raise ValueError(f"fact source is outside the index: {chunk_id}")
            version_key = (source.get("doc_id"), source.get("version"))
            if version_key not in allowed:
                raise ValueError(f"fact source version is outside the index: {chunk_id}")
            if (
                source.get("doc_id") != record["doc_id"]
                or source.get("version") != record["version"]
                or source.get("start_byte") != record["start_byte"]
                or source.get("end_byte") != record["end_byte"]
                or source.get("chunk_hash") != record["chunk_hash"]
                or source.get("content_hash") != record["content_hash"]
            ):
                raise ValueError(f"fact source does not match chunk {chunk_id}")


def validate_openie_coverage(save_dir: Path, config: HippoRagConfig, source_map: dict[str, Any]) -> None:
    openie_docs = load_openie_docs(save_dir, config)
    openie_ids = []
    for item in openie_docs:
        hippo_id = item.get("idx")
        passage = item.get("passage")
        if not isinstance(hippo_id, str) or not isinstance(passage, str):
            raise ValueError("OpenIE state contains an invalid document")
        if hipporag_chunk_id(passage) != hippo_id:
            raise ValueError(f"OpenIE passage id does not match text: {hippo_id}")
        openie_ids.append(hippo_id)
    if set(openie_ids) != set(source_map["hipporag_to_chunks"]):
        raise ValueError("OpenIE passages do not match the source map")
    if len(openie_ids) != len(set(openie_ids)):
        raise ValueError("OpenIE state contains duplicate passages")


class SnapshotIndex:
    """Read-only ranking handle bound to one published snapshot."""

    def __init__(
        self,
        manifest: IndexManifest,
        source_map: dict[str, Any],
        rag: Any | None,
    ) -> None:
        self._manifest = manifest
        self._source_map = source_map
        self._rag = rag
        self._allowed_versions = {item.key for item in manifest.versions}

    @property
    def manifest(self) -> IndexManifest:
        return self._manifest

    def rank(self, question: str, *, limit: int) -> Sequence[RankedChunk]:
        if type(limit) is not int or not RANK_LIMIT_MIN <= limit <= RANK_LIMIT_MAX:
            raise ValueError("limit must be an integer from 1 to 100")
        if not isinstance(question, str) or not question.strip():
            raise ValueError("question is blank")
        if not self._manifest.versions:
            return []
        if self._rag is None:
            raise RuntimeError("index is not loaded")

        ranked: list[RankedChunk] = []
        seen_ids: set[str] = set()
        for text, score in retrieve_passages(self._rag, question, limit):
            if not isfinite(score):
                raise ValueError("invalid retrieval score")
            hippo_id = hipporag_chunk_id(text)
            sources = self._source_map["chunks_by_hipporag_id"].get(hippo_id)
            if not sources:
                raise ValueError("rank returned a passage outside the selected index")
            for chunk in sources:
                if chunk.ref.key not in self._allowed_versions:
                    raise ValueError("rank returned a chunk outside the selected index")
                if chunk.text != text:
                    raise ValueError("rank passage text does not match the source map")
                if chunk.ref.chunk_id in seen_ids:
                    continue
                seen_ids.add(chunk.ref.chunk_id)
                ranked.append(RankedChunk(chunk, float(score)))
        return ranked


def load_index(index_dir: Path, config: HippoRagConfig) -> SnapshotIndex:
    validate_config(config)
    index_dir = Path(index_dir)
    if not index_dir.is_dir():
        raise FileNotFoundError(f"index_dir does not exist: {index_dir}")

    stored_config = read_json(require_file(index_dir / CONFIG_NAME))
    expected_config = config_payload(config)
    if stored_config != expected_config:
        raise ValueError("index config does not match the requested HippoRagConfig")

    manifest = manifest_from_payload(read_json(require_file(index_dir / MANIFEST_NAME)))
    expected_config_id = compute_config_id(config)
    expected_index_id = compute_index_id(manifest.versions, config)
    if manifest.config_id != expected_config_id:
        raise ValueError("manifest config_id does not match the requested config")
    if manifest.index_id != expected_index_id:
        raise ValueError("manifest index_id does not match versions and config")

    source_map = validate_source_map(
        read_json(require_file(index_dir / SOURCE_MAP_NAME)),
        manifest.versions,
    )
    validate_fact_sources(
        read_json(require_file(index_dir / FACT_SOURCES_NAME)),
        source_map,
        manifest.versions,
    )

    rag = None
    if manifest.versions:
        save_dir = hipporag_dir(index_dir)
        missing = [str(path) for path in required_artifacts(save_dir, config) if not path.is_file()]
        if missing:
            raise FileNotFoundError("HippoRAG artifacts missing: " + ", ".join(missing))
        validate_openie_coverage(save_dir, config, source_map)
        rag = open_hipporag_index(save_dir, config)

    return SnapshotIndex(manifest, source_map, rag)
