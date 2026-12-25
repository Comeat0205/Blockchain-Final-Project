"""UTF-8 document parsing and byte-addressed chunking for parser utf8-v1."""

from __future__ import annotations

import hashlib
import re

from contracts.models import (
    Chunk,
    EvidenceRef,
    HippoRagConfig,
    ParsedDocument,
    VersionDigest,
    VersionKey,
)

PARSER_VERSION = "utf8-v1"
CHUNK_SIZE = 500
CHUNK_OVERLAP = 50
CHUNK_STEP = CHUNK_SIZE - CHUNK_OVERLAP
MAX_CHARS = 1_000_000
MAX_SAFE_INTEGER = 9_007_199_254_740_991
DOC_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def sha256_hex(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def chunk_id_for(key: VersionKey, start_byte: int, end_byte: int) -> str:
    return f"{key.doc_id}:v{key.version}:b{start_byte}-{end_byte}"


def validate_version_key(key: VersionKey) -> None:
    if not isinstance(key, VersionKey):
        raise TypeError("key must be a VersionKey")
    if not isinstance(key.doc_id, str) or DOC_ID_PATTERN.fullmatch(key.doc_id) is None:
        raise ValueError("doc_id must match ^[A-Za-z0-9_-]{1,64}$")
    if type(key.version) is not int or not 1 <= key.version <= MAX_SAFE_INTEGER:
        raise ValueError("version must be an integer from 1 to 9007199254740991")


def validate_config(config: HippoRagConfig) -> None:
    if not isinstance(config, HippoRagConfig):
        raise TypeError("config must be a HippoRagConfig")
    if config.parser_version != PARSER_VERSION:
        raise ValueError(f"parser_version must be {PARSER_VERSION}")


def decode_document(raw: bytes) -> str:
    if not isinstance(raw, (bytes, bytearray)):
        raise TypeError("raw must be UTF-8 bytes")
    raw = bytes(raw)
    if not raw:
        raise ValueError("document is empty")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("document is not valid UTF-8") from exc
    if len(text) > MAX_CHARS:
        raise ValueError("document exceeds 1000000 characters")
    return text


def character_windows(text: str) -> list[tuple[int, int]]:
    length = len(text)
    if length <= CHUNK_SIZE:
        return [(0, length)]

    windows: list[tuple[int, int]] = []
    start = 0
    while start < length:
        end = min(start + CHUNK_SIZE, length)
        windows.append((start, end))
        if end == length:
            break
        start += CHUNK_STEP
    return windows


def byte_prefix_offsets(text: str) -> list[int]:
    offsets = [0]
    total = 0
    for character in text:
        total += len(character.encode("utf-8"))
        offsets.append(total)
    return offsets


def parse_document(key: VersionKey, raw: bytes, config: HippoRagConfig) -> ParsedDocument:
    validate_version_key(key)
    validate_config(config)
    text = decode_document(raw)
    raw_bytes = bytes(raw)
    offsets = byte_prefix_offsets(text)
    chunks: list[Chunk] = []

    for start_char, end_char in character_windows(text):
        start_byte = offsets[start_char]
        end_byte = offsets[end_char]
        chunk_bytes = raw_bytes[start_byte:end_byte]
        chunk_text = text[start_char:end_char]
        if chunk_bytes.decode("utf-8") != chunk_text:
            raise ValueError("chunk bytes do not match the source text")
        chunks.append(
            Chunk(
                ref=EvidenceRef(
                    chunk_id=chunk_id_for(key, start_byte, end_byte),
                    key=key,
                    start_byte=start_byte,
                    end_byte=end_byte,
                    chunk_hash=sha256_hex(chunk_bytes),
                ),
                text=chunk_text,
            )
        )

    return ParsedDocument(
        digest=VersionDigest(key=key, content_hash=sha256_hex(raw_bytes)),
        chunks=tuple(chunks),
    )
