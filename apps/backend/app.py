"""A's HTTP application entry point and dependency injection boundary."""

import json
import re
from dataclasses import asdict
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from jsonschema import Draft202012Validator

from contracts.models import (
    HippoRagConfig,
    HistoryResponse,
    KnowledgeIndexer,
    LedgerGateway,
    Mode,
    RetrievalService,
    Source,
    VersionKey,
    WriteResponse,
)

from .errors import ApiError
from .storage import DocumentStore


CONTRACT_DIR = Path(__file__).resolve().parents[2] / "contracts"
HEALTH_PATH = "/api/v1/health"
PUBLISH_PATH = "/api/v1/documents/{doc_id}/versions"
HISTORY_PATH = "/api/v1/documents/{doc_id}/history"
SCHEMAS = json.loads((CONTRACT_DIR / "schemas.json").read_text(encoding="utf-8"))
PUBLISH_VALIDATOR = Draft202012Validator(
    {**SCHEMAS, "$ref": "#/$defs/PublicPublishRequest"},
    format_checker=Draft202012Validator.FORMAT_CHECKER,
)
DOC_ID_PATTERN = re.compile(SCHEMAS["$defs"]["DocId"]["pattern"])
OPERATION_ID_PATTERN = re.compile(SCHEMAS["$defs"]["OperationId"]["pattern"])
HASH_PATTERN = re.compile(SCHEMAS["$defs"]["Hash"]["pattern"])


def _validate_doc_id(doc_id: str) -> None:
    if DOC_ID_PATTERN.fullmatch(doc_id) is None:
        raise ApiError(400, "INVALID_REQUEST", "Invalid document ID.")


def _check_ledger_response(mode: Mode, response: WriteResponse | HistoryResponse) -> None:
    if response.mode != mode:
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger provider mode does not match backend mode.")

    events = (response.event,) if isinstance(response, WriteResponse) else response.events
    for event in events:
        ids = (event.tx_id, event.record.publication_tx_id)
        if mode == "mock":
            valid = all(tx_id is None for tx_id in ids)
        else:
            valid = all(isinstance(tx_id, str) and HASH_PATTERN.fullmatch(tx_id) for tx_id in ids)
        if not valid:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Ledger provider returned inconsistent transaction IDs.")


def create_app(
    *,
    indexer: KnowledgeIndexer,
    retrieval: RetrievalService,
    ledger: LedgerGateway,
    config: HippoRagConfig,
    runtime_dir: Path,
    mode: Mode = "mock",
) -> FastAPI:
    """Expose phase 1 routes using the supplied ports and runtime directory."""
    if mode not in ("mock", "fabric"):
        raise ValueError("Unsupported backend mode")

    public_spec = json.loads((CONTRACT_DIR / "public.openapi.json").read_text(encoding="utf-8"))
    app = FastAPI(title=public_spec["info"]["title"], version=public_spec["info"]["version"])
    public_spec["paths"] = {
        path: public_spec["paths"][path] for path in (HEALTH_PATH, PUBLISH_PATH, HISTORY_PATH)
    }
    app.openapi_schema = public_spec
    app.state.indexer = indexer
    app.state.retrieval = retrieval
    app.state.ledger = ledger
    app.state.config = config
    store = DocumentStore(runtime_dir / "documents")

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "message": exc.message},
        )

    @app.get("/schemas.json", include_in_schema=False)
    def shared_schemas() -> JSONResponse:
        return JSONResponse(SCHEMAS, media_type="application/schema+json")

    @app.get(HEALTH_PATH)
    def health() -> dict[str, str]:
        return {"status": "ready", "mode": mode}

    def publish_document(doc_id: str, payload: Any) -> dict[str, Any]:
        if not PUBLISH_VALIDATOR.is_valid(payload):
            raise ApiError(400, "INVALID_REQUEST", "Publication body does not match the public contract.")
        operation_id = payload["operation_id"]
        if OPERATION_ID_PATTERN.fullmatch(operation_id) is None:
            raise ApiError(400, "INVALID_REQUEST", "Invalid operation ID.")

        dependencies = []
        for entry in payload["depends_on"]:
            _validate_doc_id(entry["doc_id"])
            dependencies.append(VersionKey(entry["doc_id"], int(entry["version"])))
        source = Source(**payload["source"])
        try:
            source.title.encode("utf-8")
            content_hash = store.put(payload["content"])
        except UnicodeEncodeError as exc:
            raise ApiError(400, "INVALID_REQUEST", "Publication text cannot be encoded as UTF-8.") from exc
        except OSError as exc:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Original document could not be stored.") from exc

        expected = payload["expected_version"]
        response = ledger.publish(
            doc_id,
            operation_id=operation_id,
            expected_version=None if expected is None else int(expected),
            content_hash=content_hash,
            source=source,
            depends_on=dependencies,
        )
        _check_ledger_response(mode, response)
        return asdict(response)

    @app.post(PUBLISH_PATH, status_code=201)
    async def publish(doc_id: str, request: Request) -> dict[str, Any]:
        _validate_doc_id(doc_id)
        media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise ApiError(400, "INVALID_REQUEST", "Publication requires application/json.")
        try:
            payload = json.loads((await request.body()).decode("utf-8"))
        except (ValueError, RecursionError) as exc:
            raise ApiError(400, "INVALID_REQUEST", "Publication requires valid UTF-8 JSON.") from exc
        return await run_in_threadpool(publish_document, doc_id, payload)

    @app.get(HISTORY_PATH)
    def history(doc_id: str) -> dict[str, Any]:
        _validate_doc_id(doc_id)
        response = ledger.history(doc_id)
        _check_ledger_response(mode, response)
        return asdict(response)

    return app
