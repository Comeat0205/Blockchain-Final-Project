"""HTTP implementation of the shared LedgerGateway port."""

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Callable, Sequence, TypeVar

import httpx
from jsonschema import Draft202012Validator

from contracts.models import (
    ErrorCode, HistoryResponse, LedgerSnapshot, Source, VersionEvent,
    VersionKey, VersionRecord, WriteResponse,
)

from .errors import ApiError


T = TypeVar("T")
_SCHEMAS = json.loads(
    (Path(__file__).resolve().parents[2] / "contracts/schemas.json").read_text(encoding="utf-8")
)
_VALIDATORS = {
    name: Draft202012Validator(
        {**_SCHEMAS, "$ref": f"#/$defs/{name}"},
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    for name in ("WriteResponse", "HistoryResponse", "LedgerSnapshot", "Error")
}
_DOC_ID = re.compile(_SCHEMAS["$defs"]["DocId"]["pattern"])
_HASH = re.compile(_SCHEMAS["$defs"]["Hash"]["pattern"])
_ERRORS: dict[tuple[int, str], tuple[ErrorCode, str]] = {
    (400, "INVALID_REQUEST"): ("INVALID_REQUEST", "Ledger request is invalid."),
    (404, "NOT_FOUND"): ("NOT_FOUND", "Document or ledger version was not found."),
    (409, "VERSION_CONFLICT"): ("VERSION_CONFLICT", "Ledger version precondition failed."),
    (409, "OPERATION_CONFLICT"): ("OPERATION_CONFLICT", "Operation ID already has a different request."),
    (503, "DEPENDENCY_UNAVAILABLE"): ("DEPENDENCY_UNAVAILABLE", "Ledger is unavailable."),
    (503, "COMMIT_UNKNOWN"): ("COMMIT_UNKNOWN", "Commit status is unknown. Retry with the original operation ID."),
}


def _unconfirmed(write: bool) -> ApiError:
    if write:
        return ApiError(503, *_ERRORS[503, "COMMIT_UNKNOWN"])
    return ApiError(503, *_ERRORS[503, "DEPENDENCY_UNAVAILABLE"])


def _document_path(doc_id: str) -> str:
    if not _DOC_ID.fullmatch(doc_id):
        raise ApiError(400, *_ERRORS[400, "INVALID_REQUEST"])
    return f"/internal/v1/documents/{doc_id}"


def _key(data: dict) -> VersionKey:
    if not _DOC_ID.fullmatch(data["doc_id"]):
        raise ValueError("Noncanonical document ID")
    return VersionKey(data["doc_id"], int(data["version"]))


def _tx_id(value: str | None) -> str:
    if value is None or not _HASH.fullmatch(value):
        raise ValueError("A Fabric transaction ID is required")
    return value


def _record(data: dict) -> VersionRecord:
    source = Source(**data["source"])
    source.title.encode("utf-8")
    previous = data["previous_version"]
    if not _HASH.fullmatch(data["content_hash"]):
        raise ValueError("Noncanonical content hash")
    return VersionRecord(
        key=_key(data["key"]),
        content_hash=data["content_hash"],
        source=source,
        previous_version=None if previous is None else int(previous),
        depends_on=tuple(_key(item) for item in data["depends_on"]),
        published_revision=int(data["published_revision"]),
        publication_tx_id=_tx_id(data["publication_tx_id"]),
    )


def _event(data: dict) -> VersionEvent:
    record = _record(data["record"])
    tx_id = _tx_id(data["tx_id"])
    revision = int(data["revision"])
    reason = data["reason"]
    if data["kind"] == "revoke":
        if not reason or revision <= record.published_revision or tx_id == record.publication_tx_id:
            raise ValueError("Inconsistent revocation receipt")
        reason.encode("utf-8")
    elif reason is not None or revision != record.published_revision or tx_id != record.publication_tx_id:
        raise ValueError("Inconsistent publication receipt")
    return VersionEvent(data["kind"], revision, record, tx_id, reason)


class FabricLedgerGateway:
    def __init__(
        self, base_url: str, token: str, *, transport: httpx.BaseTransport | None = None,
    ) -> None:
        try:
            url = httpx.URL(base_url)
        except httpx.InvalidURL:
            raise ValueError("Set a valid TRACERAG_GATEWAY_URL.") from None
        local_http = url.scheme == "http" and url.host in ("127.0.0.1", "::1", "localhost")
        if (
            not url.host or (url.scheme != "https" and not local_http)
            or url.username or url.password or url.query or url.fragment or url.path not in ("", "/")
        ):
            raise ValueError("Set a gateway origin using HTTPS or loopback HTTP.")
        if not token or not token.isascii() or any(not 33 <= ord(char) <= 126 for char in token):
            raise ValueError("Set a valid TRACERAG_GATEWAY_TOKEN in the environment.")
        self._client = httpx.Client(
            base_url=url,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def _call(
        self, method: str, path: str, schema: str, decode: Callable[[dict], T],
        *, body: dict | None = None, write: bool = False, success: int = 200,
    ) -> T:
        unknown: ApiError | None = None
        # An ambiguous write can be replayed once with the identical operation ID and body.
        for _ in range(2 if write else 1):
            try:
                data = self._request(method, path, schema, body, write, success)
                return decode(data)
            except (ValueError, RecursionError):
                error = _unconfirmed(write)
            except ApiError as exc:
                error = exc
            if write and error.code == "COMMIT_UNKNOWN":
                unknown = error
                continue
            raise (unknown or error) from None
        assert unknown is not None
        raise unknown from None

    def _request(
        self, method: str, path: str, schema: str, body: dict | None, write: bool, success: int,
    ) -> dict:
        timeout = httpx.Timeout(55.0 if write else 15.0, connect=5.0, write=10.0, pool=5.0)
        try:
            response = self._client.request(method, path, json=body, timeout=timeout)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout):
            raise _unconfirmed(False) from None
        except httpx.RequestError:
            raise _unconfirmed(write) from None
        if response.status_code == 401:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger gateway rejected its credentials.")
        payload = json.loads(response.content.decode("utf-8"))
        if response.status_code != success:
            if _VALIDATORS["Error"].is_valid(payload):
                mapped = _ERRORS.get((response.status_code, payload["code"]))
                if mapped is not None:
                    raise ApiError(response.status_code, *mapped)
            raise _unconfirmed(write)
        if not _VALIDATORS[schema].is_valid(payload) or payload["mode"] != "fabric":
            raise _unconfirmed(write)
        return payload

    def publish(
        self, doc_id: str, *, operation_id: str, expected_version: int | None,
        content_hash: str, source: Source, depends_on: Sequence[VersionKey],
    ) -> WriteResponse:
        def decode(data: dict) -> WriteResponse:
            event = _event(data["event"])
            record = event.record
            if (
                record.key != VersionKey(doc_id, (expected_version or 0) + 1)
                or event.kind != ("publish" if expected_version is None else "update")
                or record.previous_version != expected_version
                or record.content_hash != content_hash
                or record.source != source
                or set(record.depends_on) != set(depends_on)
                or len(record.depends_on) != len(depends_on)
            ):
                raise ValueError("Receipt does not match the requested publication")
            return WriteResponse("fabric", event)

        return self._call(
            "POST", _document_path(doc_id) + "/versions", "WriteResponse", decode,
            body={
                "operation_id": operation_id, "expected_version": expected_version,
                "content_hash": content_hash, "source": asdict(source),
                "depends_on": [asdict(item) for item in depends_on],
            },
            write=True, success=201,
        )

    def revoke(self, key: VersionKey, *, operation_id: str, reason: str) -> WriteResponse:
        def decode(data: dict) -> WriteResponse:
            event = _event(data["event"])
            if event.kind != "revoke" or event.record.key != key or event.reason != reason:
                raise ValueError("Receipt does not match the requested revocation")
            return WriteResponse("fabric", event)

        return self._call(
            "POST", _document_path(key.doc_id) + f"/versions/{key.version}/revoke",
            "WriteResponse", decode, body={"operation_id": operation_id, "reason": reason}, write=True,
        )

    def history(self, doc_id: str) -> HistoryResponse:
        def decode(data: dict) -> HistoryResponse:
            events = tuple(_event(item) for item in data["events"])
            if any(item.record.key.doc_id != doc_id for item in events) or any(
                first.revision >= second.revision for first, second in zip(events, events[1:])
            ):
                raise ValueError("Inconsistent document history")
            return HistoryResponse("fabric", events)

        return self._call("GET", _document_path(doc_id) + "/history", "HistoryResponse", decode)

    def resolve(self, *, as_of_revision: int | None) -> LedgerSnapshot:
        def decode(data: dict) -> LedgerSnapshot:
            revision = int(data["ledger_revision"])
            records = tuple(_record(item) for item in data["records"])
            if (
                (as_of_revision is not None and revision != as_of_revision)
                or any(item.published_revision > revision for item in records)
                or len({item.key.doc_id for item in records}) != len(records)
            ):
                raise ValueError("Inconsistent ledger snapshot")
            return LedgerSnapshot("fabric", revision, records)

        return self._call(
            "POST", "/internal/v1/versions/resolve", "LedgerSnapshot", decode,
            body={"as_of_revision": as_of_revision},
        )
