"""Build one snapshot index and persist graph, vectors and source maps."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Sequence

from contracts.models import HippoRagConfig, IndexManifest, ParsedDocument

from .hipporag_adapter import (
    build_hipporag_index,
    hipporag_dir,
    load_openie_docs,
    required_artifacts,
)
from .identity import compute_config_id, compute_index_id, config_payload
from .mapping import associate_openie_sources, build_source_map, validate_documents, versions_from_documents
from .parser import validate_config
from .store import (
    CONFIG_NAME,
    FACT_SOURCES_NAME,
    MANIFEST_NAME,
    SOURCE_MAP_NAME,
    cleanup_dir,
    prepare_output_dir,
    publish_build,
    write_json,
)


def manifest_payload(manifest: IndexManifest) -> dict:
    return {
        "index_id": manifest.index_id,
        "config_id": manifest.config_id,
        "versions": [
            {
                "doc_id": item.key.doc_id,
                "version": item.key.version,
                "content_hash": item.content_hash,
            }
            for item in manifest.versions
        ],
    }


def build_index(
    documents: Sequence[ParsedDocument], config: HippoRagConfig, output_dir: Path
) -> IndexManifest:
    validate_config(config)
    ordered = validate_documents(documents)
    versions = versions_from_documents(ordered)
    manifest = IndexManifest(
        index_id=compute_index_id(versions, config),
        config_id=compute_config_id(config),
        versions=versions,
    )

    output_dir = Path(output_dir)
    prepare_output_dir(output_dir)
    temp_dir = Path(tempfile.mkdtemp(prefix=f".{output_dir.name}.", dir=str(output_dir.parent)))
    try:
        source_map = build_source_map(ordered)
        write_json(temp_dir / SOURCE_MAP_NAME, {
            "chunks": source_map["chunks"],
            "hipporag_to_chunks": source_map["hipporag_to_chunks"],
        })
        write_json(temp_dir / CONFIG_NAME, config_payload(config))
        write_json(temp_dir / MANIFEST_NAME, manifest_payload(manifest))

        save_dir = build_hipporag_index(source_map["unique_passages"], config, temp_dir)
        if source_map["unique_passages"]:
            missing = [str(path) for path in required_artifacts(save_dir, config) if not path.is_file()]
            if missing:
                raise FileNotFoundError("HippoRAG artifacts missing: " + ", ".join(missing))
            openie_docs = load_openie_docs(save_dir, config)
            write_json(temp_dir / FACT_SOURCES_NAME, associate_openie_sources(openie_docs, source_map))
        else:
            hipporag_dir(temp_dir).mkdir(parents=True, exist_ok=True)
            write_json(temp_dir / FACT_SOURCES_NAME, {"facts": []})

        publish_build(temp_dir, output_dir)
    except Exception:
        cleanup_dir(temp_dir)
        if output_dir.exists() and not any(output_dir.iterdir()):
            output_dir.rmdir()
        raise
    return manifest
