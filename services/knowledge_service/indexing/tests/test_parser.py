import hashlib
import json
from pathlib import Path

import pytest

from contracts.models import HippoRagConfig, VersionKey
from services.knowledge_service.indexing.api import parse_document
from services.knowledge_service.indexing.parser import (
    CHUNK_SIZE,
    CHUNK_STEP,
    MAX_CHARS,
    character_windows,
)

ROOT = Path(__file__).resolve().parents[4]
CONFIG = HippoRagConfig(
    "d5c8329422e0a0b834a15874545cb6a74b4f9b26",
    "utf8-v1",
    "gpt-4o-mini",
    "text-embedding-3-small",
)


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def parse(doc_id: str, version: int, text: str, config: HippoRagConfig = CONFIG):
    return parse_document(VersionKey(doc_id, version), text.encode("utf-8"), config)


def test_sample_course_notice_uses_utf8_byte_ids():
    sample = json.loads((ROOT / "datasets/samples/documents.json").read_text(encoding="utf-8"))
    v1 = sample["operations"][0]["payload"]["content"]
    v2 = sample["operations"][1]["payload"]["content"]

    parsed_v1 = parse(sample["doc_id"], 1, v1)
    parsed_v2 = parse(sample["doc_id"], 2, v2)

    assert parsed_v1.digest.content_hash == digest(v1.encode("utf-8"))
    assert len(parsed_v1.chunks) == 1
    chunk = parsed_v1.chunks[0]
    raw = v1.encode("utf-8")
    assert chunk.text == v1
    assert chunk.ref.chunk_id == "course-notice:v1:b0-36"
    assert chunk.ref.start_byte == 0
    assert chunk.ref.end_byte == 36
    assert chunk.ref.chunk_hash == digest(raw)
    assert parsed_v2.chunks[0].ref.chunk_id == "course-notice:v2:b0-36"
    assert parsed_v2.chunks[0].text == v2


def test_same_text_keeps_independent_source_ids():
    text = "课程实验提交窗口为周五。"
    first = parse("doc-a", 1, text).chunks[0]
    second = parse("doc-b", 1, text).chunks[0]
    third = parse("doc-a", 2, text).chunks[0]

    assert first.text == second.text == third.text
    assert first.ref.chunk_hash == second.ref.chunk_hash == third.ref.chunk_hash
    assert {first.ref.chunk_id, second.ref.chunk_id, third.ref.chunk_id} == {
        "doc-a:v1:b0-36",
        "doc-b:v1:b0-36",
        "doc-a:v2:b0-36",
    }


def test_preserves_spaces_newlines_and_does_not_normalize_unicode():
    text = "  课程\n提交  "
    parsed = parse("notice", 1, text)
    raw = text.encode("utf-8")

    assert parsed.chunks[0].text == text
    assert parsed.chunks[0].text.encode("utf-8") == raw
    assert parsed.digest.content_hash == digest(raw)

    composed = parse("notice", 1, "é")
    decomposed = parse("notice", 1, "e\u0301")
    assert composed.chunks[0].text != decomposed.chunks[0].text
    assert composed.digest.content_hash != decomposed.digest.content_hash


def test_chinese_offsets_are_bytes_not_character_indexes():
    text = "课程实验"
    parsed = parse("notice", 1, text)
    chunk = parsed.chunks[0]

    assert len(text) == 4
    assert chunk.ref.start_byte == 0
    assert chunk.ref.end_byte == 12
    assert chunk.ref.chunk_id == "notice:v1:b0-12"


def test_short_document_is_a_single_chunk():
    text = "a" * CHUNK_SIZE
    parsed = parse("notice", 1, text)

    assert character_windows(text) == [(0, CHUNK_SIZE)]
    assert len(parsed.chunks) == 1
    assert parsed.chunks[0].ref.chunk_id == f"notice:v1:b0-{CHUNK_SIZE}"


def test_sliding_window_uses_500_character_chunks_and_50_overlap():
    text = "".join(str(index % 10) for index in range(501))
    parsed = parse("notice", 1, text)

    assert [(chunk.ref.start_byte, chunk.ref.end_byte) for chunk in parsed.chunks] == [
        (0, 500),
        (450, 501),
    ]
    assert parsed.chunks[0].text == text[:500]
    assert parsed.chunks[1].text == text[450:]
    assert parsed.chunks[0].text[-50:] == parsed.chunks[1].text[:50]
    assert parsed.chunks[1].ref.chunk_id == "notice:v1:b450-501"


def test_last_window_stops_after_covering_the_document_end():
    exact = "b" * 950
    extra = "b" * 951

    exact_chunks = parse("notice", 1, exact).chunks
    extra_chunks = parse("notice", 1, extra).chunks

    assert [(chunk.ref.start_byte, chunk.ref.end_byte) for chunk in exact_chunks] == [
        (0, 500),
        (CHUNK_STEP, 950),
    ]
    assert [(chunk.ref.start_byte, chunk.ref.end_byte) for chunk in extra_chunks] == [
        (0, 500),
        (CHUNK_STEP, 950),
        (CHUNK_STEP * 2, 951),
    ]
    assert extra_chunks[-1].text == extra[-51:]


def test_mixed_ascii_and_chinese_windows_use_byte_offsets():
    text = ("汉" * 499) + "A" + ("字" * 10)
    parsed = parse("notice", 1, text)
    raw = text.encode("utf-8")

    first, second = parsed.chunks
    assert first.text == text[:500]
    assert second.text == text[450:]
    assert first.ref.start_byte == 0
    assert first.ref.end_byte == len(text[:500].encode("utf-8"))
    assert second.ref.start_byte == len(text[:450].encode("utf-8"))
    assert second.ref.end_byte == len(raw)
    assert raw[first.ref.start_byte:first.ref.end_byte].decode("utf-8") == first.text
    assert raw[second.ref.start_byte:second.ref.end_byte].decode("utf-8") == second.text
    assert first.ref.chunk_hash == digest(raw[first.ref.start_byte:first.ref.end_byte])
    assert second.ref.chunk_id == f"notice:v1:b{second.ref.start_byte}-{second.ref.end_byte}"


@pytest.mark.parametrize(
    "doc_id, version",
    [
        ("", 1),
        ("bad id", 1),
        ("course-notice", 0),
        ("course-notice", True),
    ],
)
def test_rejects_invalid_version_key(doc_id, version):
    with pytest.raises((TypeError, ValueError)):
        parse_document(VersionKey(doc_id, version), "正文".encode("utf-8"), CONFIG)


def test_rejects_empty_invalid_utf8_and_oversized_documents():
    key = VersionKey("notice", 1)
    with pytest.raises(ValueError, match="empty"):
        parse_document(key, b"", CONFIG)
    with pytest.raises(ValueError, match="UTF-8"):
        parse_document(key, b"\xff\xfe", CONFIG)
    with pytest.raises(ValueError, match="1000000"):
        parse_document(key, ("a" * (MAX_CHARS + 1)).encode("utf-8"), CONFIG)
    with pytest.raises(TypeError, match="bytes"):
        parse_document(key, "正文", CONFIG)


def test_rejects_unsupported_parser_version():
    config = HippoRagConfig(
        CONFIG.upstream_revision,
        "utf8-v0",
        CONFIG.llm_model,
        CONFIG.embedding_model,
    )
    with pytest.raises(ValueError, match="utf8-v1"):
        parse("notice", 1, "正文", config)
