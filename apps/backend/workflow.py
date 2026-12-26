"""A's pinned-snapshot query and citation verification workflow."""

from dataclasses import asdict
from typing import Callable, TypeVar

from contracts.models import (
    DocumentListResponse, EvidenceRef, HippoRagConfig, KnowledgeGraphResponse, LedgerGateway,
    LedgerSnapshot, Mode, VerifiedEvidence,
)

from .errors import ApiError
from .evidence import EvidenceVerifier
from .graph import project_graph
from .indexes import SnapshotIndexes
from .ports import CitationGenerator
from .storage import DocumentStore


T = TypeVar("T")


def ledger_call(call: Callable[[], T], *, write: bool = False) -> T:
    try:
        return call()
    except TimeoutError as exc:
        if write:
            raise ApiError(503, "COMMIT_UNKNOWN", "Commit status is unknown. Retry with the original operation ID.") from exc
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger is unavailable.") from exc
    except ConnectionError as exc:
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger is unavailable.") from exc


class Workflow:
    def __init__(
        self, ledger: LedgerGateway, retrieval: CitationGenerator, config: HippoRagConfig,
        store: DocumentStore, indexes: SnapshotIndexes, mode: Mode,
    ) -> None:
        self.ledger = ledger
        self.retrieval = retrieval
        self.config = config
        self.store = store
        self.indexes = indexes
        self.mode = mode

    def _snapshot(self, requested: int | None) -> LedgerSnapshot:
        snapshot = ledger_call(lambda: self.ledger.resolve(as_of_revision=requested))
        if snapshot.mode != self.mode or (requested is not None and requested != snapshot.ledger_revision):
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger provider returned an inconsistent snapshot.")
        return snapshot

    def list_documents(self, revision: int | None) -> DocumentListResponse:
        snapshot = self._snapshot(revision)
        items = tuple(sorted(snapshot.records, key=lambda record: record.key.doc_id))
        return DocumentListResponse(snapshot.mode, snapshot.ledger_revision, items)

    def knowledge_graph(
        self, revision: int | None, *, doc_id: str | None, limit: int,
    ) -> KnowledgeGraphResponse:
        snapshot = self._snapshot(revision)
        if not snapshot.records or (doc_id is not None and not any(
            record.key.doc_id == doc_id for record in snapshot.records
        )):
            return KnowledgeGraphResponse(snapshot.mode, snapshot.ledger_revision, (), (), False)
        view = self.indexes.get_graph(snapshot)
        return project_graph(snapshot, view, EvidenceVerifier(self.store, snapshot), doc_id=doc_id, limit=limit)

    def query(self, question: str, *, revision: int | None, top_k: int) -> dict:
        snapshot = self._snapshot(revision)
        common = {"mode": snapshot.mode, "ledger_revision": snapshot.ledger_revision}
        abstain = {**common, "status": "insufficient_evidence", "answer": None, "citations": []}
        if not snapshot.records:
            return abstain
        verifier = EvidenceVerifier(self.store, snapshot)
        verified: dict[str, VerifiedEvidence] = {}
        limit = max(10, 3 * top_k)
        try:
            index = self.indexes.get(snapshot)
            for candidate_limit in (limit, 100):
                candidates = self.retrieval.retrieve_evidence(question, index, limit=candidate_limit)
                for item in candidates:
                    ref = item.chunk.ref
                    if ref.chunk_id in verified:
                        continue
                    result = verifier.verify(ref, candidate_text=item.chunk.text)
                    if isinstance(result, VerifiedEvidence):
                        verified[ref.chunk_id] = result
                    if len(verified) >= top_k:
                        break
                if len(verified) >= top_k or len(candidates) < candidate_limit:
                    break
            if not verified:
                return abstain
            draft = self.retrieval.generate_answer(
                question, tuple(verified.values()), self.config, max_citations=top_k,
            )
        except (TimeoutError, ConnectionError) as exc:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Knowledge service is unavailable.") from exc
        ids = tuple(dict.fromkeys(draft.cited_chunk_ids))
        if not draft.text or not draft.text.strip() or len(draft.text) > 20000 or not ids:
            return abstain
        if len(ids) > top_k or any(chunk_id not in verified for chunk_id in ids):
            return abstain
        citations = []
        for chunk_id in ids:
            item = verified[chunk_id]
            citations.append({
                "ref": asdict(item.chunk.ref), "text": item.chunk.text,
                "content_hash": item.record.content_hash, "source": asdict(item.record.source),
                "publication_tx_id": item.record.publication_tx_id,
            })
        return {**common, "status": "answered", "answer": draft.text, "citations": citations}

    def verify(self, ref: EvidenceRef, revision: int) -> dict:
        snapshot = self._snapshot(revision)
        result = EvidenceVerifier(self.store, snapshot).verify(ref)
        response = {"mode": snapshot.mode, "ledger_revision": snapshot.ledger_revision, "ref": asdict(ref)}
        if snapshot.mode == "mock":
            return {**response, "verdict": "mock", "reason": None}
        if isinstance(result, VerifiedEvidence):
            return {**response, "verdict": "verified", "reason": None}
        return {**response, "verdict": "rejected", "reason": result}
