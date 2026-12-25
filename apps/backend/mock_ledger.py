"""Process-local LedgerGateway test double for publication and history."""

from threading import Lock
from typing import Sequence

from contracts.models import (
    HistoryResponse,
    LedgerSnapshot,
    Source,
    VersionEvent,
    VersionKey,
    VersionRecord,
    WriteResponse,
)

from .errors import ApiError


class MockLedgerGateway:
    def __init__(self) -> None:
        self._lock = Lock()
        self._revision = 0
        self._events: dict[str, list[VersionEvent]] = {}
        self._operations: dict[str, WriteResponse] = {}

    def publish(
        self,
        doc_id: str,
        *,
        operation_id: str,
        expected_version: int | None,
        content_hash: str,
        source: Source,
        depends_on: Sequence[VersionKey],
    ) -> WriteResponse:
        dependencies = tuple(sorted(depends_on, key=lambda key: (key.doc_id, key.version)))
        with self._lock:
            previous = self._operations.get(operation_id)
            if previous is not None:
                record = previous.event.record
                if (
                    record.key.doc_id == doc_id
                    and record.previous_version == expected_version
                    and record.content_hash == content_hash
                    and record.source == source
                    and record.depends_on == dependencies
                ):
                    return previous
                raise ApiError(409, "OPERATION_CONFLICT", "Operation ID already has a different request.")

            history = self._events.get(doc_id)
            latest = history[-1].record.key.version if history else None
            if latest is None and expected_version is not None:
                raise ApiError(404, "NOT_FOUND", "Document was not found.")
            if expected_version != latest:
                raise ApiError(409, "VERSION_CONFLICT", "Expected version does not match the latest version.")

            for key in dependencies:
                dependency_history = self._events.get(key.doc_id, ())
                if not 1 <= key.version <= len(dependency_history):
                    raise ApiError(404, "NOT_FOUND", "A dependency version was not found.")

            revision = self._revision + 1
            record = VersionRecord(
                key=VersionKey(doc_id, 1 if latest is None else latest + 1),
                content_hash=content_hash,
                source=source,
                previous_version=latest,
                depends_on=dependencies,
                published_revision=revision,
                publication_tx_id=None,
            )
            event = VersionEvent(
                kind="publish" if latest is None else "update",
                revision=revision,
                record=record,
                tx_id=None,
                reason=None,
            )
            response = WriteResponse(mode="mock", event=event)
            self._events.setdefault(doc_id, []).append(event)
            self._operations[operation_id] = response
            self._revision = revision
            return response

    def history(self, doc_id: str) -> HistoryResponse:
        with self._lock:
            events = self._events.get(doc_id)
            if events is None:
                raise ApiError(404, "NOT_FOUND", "Document was not found.")
            return HistoryResponse(mode="mock", events=tuple(events))

    def revoke(self, key: VersionKey, *, operation_id: str, reason: str) -> WriteResponse:
        raise NotImplementedError("Revocation is outside the phase 1 test double")

    def resolve(self, *, as_of_revision: int | None) -> LedgerSnapshot:
        raise NotImplementedError("Snapshot resolution is outside the phase 1 test double")
