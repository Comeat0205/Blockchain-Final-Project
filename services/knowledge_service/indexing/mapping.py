"""Map TraceRAG chunks onto HippoRAG passages without dropping duplicate sources."""

from __future__ import annotations

import hashlib
from typing import Any, Sequence

from contracts.models import Chunk, EvidenceRef, ParsedDocument, VersionDigest, VersionKey

from .parser import chunk_id_for, sha256_hex, validate_version_key


def hipporag_chunk_id(text: str) -> str:
    return "chunk-" + hashlib.md5(text.encode("utf-8")).hexdigest()


def chunk_record(chunk: Chunk, content_hash: str) -> dict[str, Any]:
    return {
        "chunk_id": chunk.ref.chunk_id,
        "doc_id": chunk.ref.key.doc_id,
        "version": chunk.ref.key.version,
        "start_byte": chunk.ref.start_byte,
        "end_byte": chunk.ref.end_byte,
        "chunk_hash": chunk.ref.chunk_hash,
        "content_hash": content_hash,
        "text": chunk.text,
        "hipporag_chunk_id": hipporag_chunk_id(chunk.text),
    }


def validate_parsed_document(document: ParsedDocument) -> None:
    if not isinstance(document, ParsedDocument):
        raise TypeError("documents must contain ParsedDocument values")
    validate_version_key(document.digest.key)
    if not document.chunks:
        raise ValueError(f"{document.digest.key.doc_id} has no chunks")

    seen_ids: set[str] = set()
    for chunk in document.chunks:
        if not isinstance(chunk, Chunk):
            raise TypeError("parsed chunks must be Chunk values")
        if chunk.ref.key != document.digest.key:
            raise ValueError("chunk version key does not match document digest")
        expected_id = chunk_id_for(chunk.ref.key, chunk.ref.start_byte, chunk.ref.end_byte)
        if chunk.ref.chunk_id != expected_id:
            raise ValueError(f"chunk_id does not match byte span: {chunk.ref.chunk_id}")
        raw = chunk.text.encode("utf-8")
        if chunk.ref.end_byte - chunk.ref.start_byte != len(raw):
            raise ValueError(f"chunk byte span does not match text: {chunk.ref.chunk_id}")
        if chunk.ref.chunk_hash != sha256_hex(raw):
            raise ValueError(f"chunk_hash does not match text: {chunk.ref.chunk_id}")
        if chunk.ref.chunk_id in seen_ids:
            raise ValueError(f"duplicate chunk_id in one document: {chunk.ref.chunk_id}")
        seen_ids.add(chunk.ref.chunk_id)


def validate_documents(documents: Sequence[ParsedDocument]) -> tuple[ParsedDocument, ...]:
    if not isinstance(documents, Sequence) or isinstance(documents, (str, bytes)):
        raise TypeError("documents must be a sequence of ParsedDocument")

    ordered = []
    seen_docs: set[str] = set()
    seen_chunks: set[str] = set()
    for document in documents:
        validate_parsed_document(document)
        doc_id = document.digest.key.doc_id
        if doc_id in seen_docs:
            raise ValueError(f"multiple versions of {doc_id} cannot share one index")
        seen_docs.add(doc_id)
        for chunk in document.chunks:
            if chunk.ref.chunk_id in seen_chunks:
                raise ValueError(f"duplicate chunk_id across documents: {chunk.ref.chunk_id}")
            seen_chunks.add(chunk.ref.chunk_id)
        ordered.append(document)

    ordered.sort(key=lambda item: (item.digest.key.doc_id, item.digest.key.version))
    return tuple(ordered)


def build_source_map(documents: Sequence[ParsedDocument]) -> dict[str, Any]:
    chunks: list[dict[str, Any]] = []
    hipporag_to_chunks: dict[str, list[str]] = {}
    unique_passages: list[str] = []
    seen_passages: set[str] = set()

    for document in documents:
        for chunk in document.chunks:
            record = chunk_record(chunk, document.digest.content_hash)
            chunks.append(record)
            hippo_id = record["hipporag_chunk_id"]
            hipporag_to_chunks.setdefault(hippo_id, []).append(record["chunk_id"])
            if chunk.text not in seen_passages:
                unique_passages.append(chunk.text)
                seen_passages.add(chunk.text)

    chunks.sort(key=lambda item: item["chunk_id"])
    for source_ids in hipporag_to_chunks.values():
        source_ids.sort()

    return {
        "chunks": chunks,
        "hipporag_to_chunks": dict(sorted(hipporag_to_chunks.items())),
        "unique_passages": unique_passages,
    }


def associate_openie_sources(openie_docs: Sequence[dict[str, Any]], source_map: dict[str, Any]) -> dict[str, Any]:
    chunks_by_id = {item["chunk_id"]: item for item in source_map["chunks"]}
    facts: dict[str, dict[str, Any]] = {}

    for item in openie_docs:
        hippo_id = item.get("idx")
        source_ids = source_map["hipporag_to_chunks"].get(hippo_id, [])
        sources = [
            {
                "chunk_id": chunk_id,
                "doc_id": chunks_by_id[chunk_id]["doc_id"],
                "version": chunks_by_id[chunk_id]["version"],
                "start_byte": chunks_by_id[chunk_id]["start_byte"],
                "end_byte": chunks_by_id[chunk_id]["end_byte"],
                "chunk_hash": chunks_by_id[chunk_id]["chunk_hash"],
                "content_hash": chunks_by_id[chunk_id]["content_hash"],
            }
            for chunk_id in source_ids
        ]
        for triple in item.get("extracted_triples", []):
            key = canonical_triple(triple)
            fact = facts.setdefault(key, {"triple": list(triple), "sources": []})
            for source in sources:
                if source not in fact["sources"]:
                    fact["sources"].append(source)

    ordered_facts = []
    for key in sorted(facts):
        fact = facts[key]
        fact["sources"] = sorted(fact["sources"], key=lambda item: item["chunk_id"])
        ordered_facts.append(fact)
    return {"facts": ordered_facts}


def canonical_triple(triple: Sequence[Any]) -> str:
    return json_triple(triple)


def json_triple(triple: Sequence[Any]) -> str:
    return "\u241f".join(str(part) for part in triple)


def versions_from_documents(documents: Sequence[ParsedDocument]) -> tuple[VersionDigest, ...]:
    return tuple(document.digest for document in documents)


def chunk_from_record(record: dict[str, Any]) -> Chunk:
    key = VersionKey(record["doc_id"], record["version"])
    ref = EvidenceRef(
        chunk_id=record["chunk_id"],
        key=key,
        start_byte=record["start_byte"],
        end_byte=record["end_byte"],
        chunk_hash=record["chunk_hash"],
    )
    return Chunk(ref, record["text"])


def validate_source_map(payload: Any, versions: Sequence[VersionDigest]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("source_map.json must be an object")
    chunks = payload.get("chunks")
    hipporag_to_chunks = payload.get("hipporag_to_chunks")
    if not isinstance(chunks, list) or not isinstance(hipporag_to_chunks, dict):
        raise ValueError("source_map.json is missing chunks or hipporag_to_chunks")

    version_hashes = {(item.key.doc_id, item.key.version): item.content_hash for item in versions}
    records: list[dict[str, Any]] = []
    chunks_by_id: dict[str, dict[str, Any]] = {}
    expected_map: dict[str, list[str]] = {}

    for record in chunks:
        if not isinstance(record, dict):
            raise ValueError("source map chunks must be objects")
        required = (
            "chunk_id",
            "doc_id",
            "version",
            "start_byte",
            "end_byte",
            "chunk_hash",
            "content_hash",
            "text",
            "hipporag_chunk_id",
        )
        missing = [name for name in required if name not in record]
        if missing:
            raise ValueError("source map chunk is missing fields: " + ", ".join(missing))

        key = VersionKey(record["doc_id"], record["version"])
        validate_version_key(key)
        version_key = (key.doc_id, key.version)
        if version_key not in version_hashes:
            raise ValueError(f"chunk {record['chunk_id']} is outside the index manifest")
        if record["content_hash"] != version_hashes[version_key]:
            raise ValueError(f"chunk {record['chunk_id']} content_hash does not match the manifest")
        if not isinstance(record["text"], str) or not record["text"]:
            raise ValueError(f"chunk {record['chunk_id']} has empty text")
        if type(record["start_byte"]) is not int or type(record["end_byte"]) is not int:
            raise ValueError(f"chunk {record['chunk_id']} byte span must be integers")
        expected_id = chunk_id_for(key, record["start_byte"], record["end_byte"])
        if record["chunk_id"] != expected_id:
            raise ValueError(f"chunk_id does not match byte span: {record['chunk_id']}")
        raw = record["text"].encode("utf-8")
        if record["end_byte"] - record["start_byte"] != len(raw):
            raise ValueError(f"chunk byte span does not match text: {record['chunk_id']}")
        if record["chunk_hash"] != sha256_hex(raw):
            raise ValueError(f"chunk_hash does not match text: {record['chunk_id']}")
        hippo_id = hipporag_chunk_id(record["text"])
        if record["hipporag_chunk_id"] != hippo_id:
            raise ValueError(f"hipporag_chunk_id does not match text: {record['chunk_id']}")
        if record["chunk_id"] in chunks_by_id:
            raise ValueError(f"duplicate chunk_id in source map: {record['chunk_id']}")

        chunks_by_id[record["chunk_id"]] = record
        expected_map.setdefault(hippo_id, []).append(record["chunk_id"])
        records.append(record)

    if versions and not records:
        raise ValueError("non-empty manifest has no source chunks")
    if not versions and records:
        raise ValueError("empty manifest cannot contain source chunks")

    normalized_map = {}
    for hippo_id, source_ids in hipporag_to_chunks.items():
        if not isinstance(source_ids, list) or not source_ids:
            raise ValueError(f"hipporag_to_chunks[{hippo_id}] must be a non-empty list")
        normalized_map[hippo_id] = list(source_ids)
    for source_ids in expected_map.values():
        source_ids.sort()
    expected_map = dict(sorted(expected_map.items()))
    if {key: sorted(value) for key, value in normalized_map.items()} != expected_map:
        raise ValueError("hipporag_to_chunks does not match source chunks")

    records.sort(key=lambda item: item["chunk_id"])
    return {
        "chunks": records,
        "hipporag_to_chunks": expected_map,
        "chunks_by_id": chunks_by_id,
        "chunks_by_hipporag_id": {
            hippo_id: [chunk_from_record(chunks_by_id[chunk_id]) for chunk_id in source_ids]
            for hippo_id, source_ids in expected_map.items()
        },
    }
