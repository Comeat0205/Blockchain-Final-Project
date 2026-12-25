"""Verify references against one pinned ledger view and the original bytes."""

from hashlib import sha256
from typing import Literal

from contracts.models import Chunk, EvidenceRef, LedgerSnapshot, VerifiedEvidence, VersionKey

from .errors import ApiError
from .storage import DocumentStore


Rejection = Literal["not_selected", "invalid_reference", "content_mismatch"]


def ref_from_json(value: dict) -> EvidenceRef:
    key = value["key"]
    return EvidenceRef(
        value["chunk_id"], VersionKey(key["doc_id"], int(key["version"])),
        int(value["start_byte"]), int(value["end_byte"]), value["chunk_hash"],
    )


class EvidenceVerifier:
    def __init__(self, store: DocumentStore, snapshot: LedgerSnapshot) -> None:
        self.store = store
        self.snapshot = snapshot
        self.records = {record.key: record for record in snapshot.records}

    def verify(
        self, ref: EvidenceRef, *, candidate_text: str | None = None
    ) -> VerifiedEvidence | Rejection:
        record = self.records.get(ref.key)
        if record is None:
            return "not_selected"
        start, end = ref.start_byte, ref.end_byte
        expected_id = f"{ref.key.doc_id}:v{ref.key.version}:b{start}-{end}"
        if ref.chunk_id != expected_id or not 0 <= start < end:
            return "invalid_reference"
        try:
            raw = self.store.read(record.content_hash)
        except (OSError, ValueError) as exc:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Original document is unavailable.") from exc
        if sha256(raw).hexdigest() != record.content_hash:
            return "content_mismatch"
        if end > len(raw):
            return "invalid_reference"
        fragment = raw[start:end]
        try:
            text = fragment.decode("utf-8")
        except UnicodeDecodeError:
            return "invalid_reference"
        if sha256(fragment).hexdigest() != ref.chunk_hash:
            return "content_mismatch"
        if candidate_text is not None and candidate_text != text:
            return "content_mismatch"
        return VerifiedEvidence(Chunk(ref, text), record, self.snapshot.ledger_revision, self.snapshot.mode)
