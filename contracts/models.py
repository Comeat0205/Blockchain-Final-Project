"""Shared Python types. HTTP payloads are specified by schemas.json."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol, Sequence


Mode = Literal["fabric", "mock"]
ErrorCode = Literal[
    "INVALID_REQUEST", "UNAUTHORIZED", "NOT_FOUND", "VERSION_CONFLICT",
    "OPERATION_CONFLICT", "NOT_IMPLEMENTED", "DEPENDENCY_UNAVAILABLE",
    "COMMIT_UNKNOWN", "INTERNAL_ERROR",
]


@dataclass(frozen=True)
class ErrorResponse:
    code: ErrorCode
    message: str


@dataclass(frozen=True)
class VersionKey:
    doc_id: str
    version: int


@dataclass(frozen=True)
class Source:
    title: str
    uri: str | None


@dataclass(frozen=True)
class VersionDigest:
    key: VersionKey
    content_hash: str


@dataclass(frozen=True)
class VersionRecord:
    key: VersionKey
    content_hash: str
    source: Source
    previous_version: int | None
    depends_on: tuple[VersionKey, ...]
    published_revision: int
    publication_tx_id: str | None


@dataclass(frozen=True)
class VersionEvent:
    kind: Literal["publish", "update", "revoke"]
    revision: int
    record: VersionRecord
    tx_id: str | None
    reason: str | None


@dataclass(frozen=True)
class WriteResponse:
    mode: Mode
    event: VersionEvent


@dataclass(frozen=True)
class HistoryResponse:
    mode: Mode
    events: tuple[VersionEvent, ...]


@dataclass(frozen=True)
class LedgerSnapshot:
    mode: Mode
    ledger_revision: int
    records: tuple[VersionRecord, ...]


@dataclass(frozen=True)
class EvidenceRef:
    chunk_id: str
    key: VersionKey
    start_byte: int
    end_byte: int
    chunk_hash: str


@dataclass(frozen=True)
class DocumentListResponse:
    mode: Mode
    ledger_revision: int
    items: Sequence[VersionRecord]


@dataclass(frozen=True)
class GraphNode:
    node_id: str
    label: str


@dataclass(frozen=True)
class GraphEdge:
    edge_id: str
    source_node_id: str
    target_node_id: str
    predicate: str
    evidence_refs: Sequence[EvidenceRef]


@dataclass(frozen=True)
class KnowledgeGraphResponse:
    mode: Mode
    ledger_revision: int
    nodes: Sequence[GraphNode]
    edges: Sequence[GraphEdge]
    truncated: bool


@dataclass(frozen=True)
class Chunk:
    ref: EvidenceRef
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    digest: VersionDigest
    chunks: tuple[Chunk, ...]


@dataclass(frozen=True)
class HippoRagConfig:
    upstream_revision: str
    parser_version: str
    llm_model: str
    embedding_model: str
    llm_base_url: str | None = None
    embedding_base_url: str | None = None


@dataclass(frozen=True)
class IndexManifest:
    index_id: str
    config_id: str
    versions: tuple[VersionDigest, ...]


@dataclass(frozen=True)
class RankedChunk:
    chunk: Chunk
    score: float


class SharedIndex(Protocol):
    @property
    def manifest(self) -> IndexManifest: ...

    def rank(self, question: str, *, limit: int) -> Sequence[RankedChunk]: ...


@dataclass(frozen=True)
class CandidateEvidence:
    chunk: Chunk
    score: float


@dataclass(frozen=True)
class VerifiedEvidence:
    chunk: Chunk
    record: VersionRecord
    ledger_revision: int
    mode: Mode


@dataclass(frozen=True)
class AnswerDraft:
    text: str | None
    cited_chunk_ids: tuple[str, ...]


class KnowledgeIndexer(Protocol):
    def parse_document(
        self, key: VersionKey, raw: bytes, config: HippoRagConfig
    ) -> ParsedDocument: ...

    def build_index(
        self, documents: Sequence[ParsedDocument], config: HippoRagConfig, output_dir: Path
    ) -> IndexManifest: ...

    def load_index(self, index_dir: Path, config: HippoRagConfig) -> SharedIndex: ...


class RetrievalService(Protocol):
    def retrieve_evidence(
        self, question: str, index: SharedIndex, *, limit: int
    ) -> Sequence[CandidateEvidence]: ...

    def generate_answer(
        self, question: str, evidence: Sequence[VerifiedEvidence], config: HippoRagConfig
    ) -> AnswerDraft: ...


class LedgerGateway(Protocol):
    def publish(
        self, doc_id: str, *, operation_id: str, expected_version: int | None,
        content_hash: str, source: Source, depends_on: Sequence[VersionKey],
    ) -> WriteResponse: ...

    def revoke(
        self, key: VersionKey, *, operation_id: str, reason: str
    ) -> WriteResponse: ...

    def history(self, doc_id: str) -> HistoryResponse: ...

    def resolve(self, *, as_of_revision: int | None) -> LedgerSnapshot: ...
