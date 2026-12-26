"""Offline fixture index and answer generator for A's integration tests."""

import json
import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Sequence

from contracts.models import (
    AnswerDraft, CandidateEvidence, Chunk, EvidenceRef, HippoRagConfig, IndexManifest,
    ParsedDocument, RankedChunk, SharedIndex, VerifiedEvidence, VersionDigest, VersionKey,
)

from .evidence import ref_from_json
from .graph import GraphView, SourcedFact
from .indexes import version_order


def _identity(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()


def _config_id(config: HippoRagConfig) -> str:
    return _identity({"format": "mock-v1", "window": 500, "overlap": 50, "config": asdict(config)})


@dataclass(frozen=True)
class MockIndex:
    manifest: IndexManifest
    chunks: tuple[Chunk, ...]

    def rank(self, question: str, *, limit: int) -> Sequence[RankedChunk]:
        return tuple(RankedChunk(chunk, 1.0) for chunk in self.chunks[:limit])


class MockIndexer:
    def compute_index_id(
        self, versions: Sequence[VersionDigest], config: HippoRagConfig
    ) -> str:
        return _identity({
            "config": _config_id(config),
            "versions": [asdict(version) for version in sorted(versions, key=version_order)],
        })

    def parse_document(self, key: VersionKey, raw: bytes, config: HippoRagConfig) -> ParsedDocument:
        text = raw.decode("utf-8")
        chunks = []
        byte_start = 0
        for start in range(0, len(text), 450):
            fragment = text[start:start + 500]
            data = fragment.encode("utf-8")
            end = byte_start + len(data)
            ref = EvidenceRef(
                f"{key.doc_id}:v{key.version}:b{byte_start}-{end}",
                key, byte_start, end, sha256(data).hexdigest(),
            )
            chunks.append(Chunk(ref, fragment))
            if start + 500 >= len(text):
                break
            byte_start += len(fragment[:450].encode("utf-8"))
        return ParsedDocument(VersionDigest(key, sha256(raw).hexdigest()), tuple(chunks))

    def build_index(
        self, documents: Sequence[ParsedDocument], config: HippoRagConfig, output_dir: Path
    ) -> IndexManifest:
        ordered = sorted(documents, key=lambda item: version_order(item.digest))
        versions = tuple(document.digest for document in ordered)
        manifest = IndexManifest(self.compute_index_id(versions, config), _config_id(config), versions)
        data = {
            "manifest": asdict(manifest),
            "chunks": [asdict(chunk) for document in ordered for chunk in document.chunks],
        }
        (output_dir / "mock-index.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return manifest

    def load_index(self, index_dir: Path, config: HippoRagConfig) -> MockIndex:
        try:
            data = json.loads((index_dir / "mock-index.json").read_text(encoding="utf-8"))
            stored = data["manifest"]
            versions = tuple(
                VersionDigest(VersionKey(**item["key"]), item["content_hash"])
                for item in stored["versions"]
            )
            manifest = IndexManifest(stored["index_id"], stored["config_id"], versions)
            if manifest.config_id != _config_id(config) or manifest.index_id != self.compute_index_id(versions, config):
                raise ValueError("Mock manifest identity mismatch")
            chunks = tuple(Chunk(ref_from_json(item["ref"]), item["text"]) for item in data["chunks"])
            return MockIndex(manifest, chunks)
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Invalid mock index artifact") from exc

    def load_graph(self, index_dir: Path, config: HippoRagConfig) -> GraphView:
        index = self.load_index(index_dir, config)
        samples = {
            "课程实验提交窗口为周五。": ("课程实验", "提交窗口", "周五"),
            "课程实验提交窗口为周日。": ("课程实验", "提交窗口", "周日"),
        }
        return GraphView(index.manifest, tuple(
            SourcedFact(samples[chunk.text], (chunk,)) for chunk in index.chunks if chunk.text in samples
        ))


class MockRetrieval:
    def retrieve_evidence(
        self, question: str, index: SharedIndex, *, limit: int
    ) -> Sequence[CandidateEvidence]:
        return tuple(CandidateEvidence(item.chunk, item.score) for item in index.rank(question, limit=limit))

    def generate_answer(
        self, question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig,
        *, max_citations: int = 20,
    ) -> AnswerDraft:
        if "提交" in question:
            for item in evidence:
                match = re.search(r"提交窗口为(周[一二三四五六日])", item.chunk.text)
                if match:
                    return AnswerDraft(match[1], (item.chunk.ref.chunk_id,))
        if "办公室" in question:
            for owner in evidence:
                match = re.search(r"区块链课程由([^。]+)负责", owner.chunk.text)
                if match is None:
                    continue
                for office in evidence:
                    location = re.search(re.escape(match[1]) + r"办公室位于([^。]+)", office.chunk.text)
                    if location:
                        ids = tuple(dict.fromkeys((owner.chunk.ref.chunk_id, office.chunk.ref.chunk_id)))
                        if len(ids) <= max_citations:
                            return AnswerDraft(location[1], ids)
        return AnswerDraft(None, ())
