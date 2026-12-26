"""A's HTTP application entry point and dependency injection boundary."""

import json
import logging
import os
import re
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from jsonschema import Draft202012Validator
from starlette.exceptions import HTTPException

from contracts.models import (
    ErrorCode,
    ErrorResponse,
    HippoRagConfig,
    HistoryResponse,
    LedgerGateway,
    Mode,
    Source,
    VersionKey,
    WriteResponse,
)

from .errors import ApiError
from .evidence import ref_from_json
from .indexes import SnapshotIndexes
from .ports import CitationGenerator, SnapshotIndexer
from .storage import DocumentStore
from .workflow import Workflow, ledger_call


CONTRACT_DIR = Path(__file__).resolve().parents[2] / "contracts"
HEALTH_PATH = "/api/v1/health"
DOCUMENTS_PATH = "/api/v1/documents"
GRAPH_PATH = "/api/v1/knowledge-graph"
PUBLISH_PATH = "/api/v1/documents/{doc_id}/versions"
HISTORY_PATH = "/api/v1/documents/{doc_id}/history"
REVOKE_PATH = "/api/v1/documents/{doc_id}/versions/{version}/revoke"
QUERY_PATH = "/api/v1/query"
VERIFY_PATH = "/api/v1/citations/verify"
SCHEMAS = json.loads((CONTRACT_DIR / "schemas.json").read_text(encoding="utf-8"))
VALIDATORS = {
    name: Draft202012Validator(
        {**SCHEMAS, "$ref": "#/$defs/" + name},
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )
    for name in (
        "PublicPublishRequest", "RevokeRequest", "QueryRequest", "VerifyRequest", "Version", "Revision", "GraphLimit",
    )
}
DOC_ID_PATTERN = re.compile(SCHEMAS["$defs"]["DocId"]["pattern"])
OPERATION_ID_PATTERN = re.compile(SCHEMAS["$defs"]["OperationId"]["pattern"])
HASH_PATTERN = re.compile(SCHEMAS["$defs"]["Hash"]["pattern"])
INTERNAL_ERROR_MESSAGE = "An unexpected server error occurred."
logger = logging.getLogger(__name__)


def _error_response(
    status: int, code: ErrorCode, message: str, *, headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(asdict(ErrorResponse(code, message)), status_code=status, headers=headers)


def _validate_doc_id(doc_id: str) -> None:
    if DOC_ID_PATTERN.fullmatch(doc_id) is None:
        raise ApiError(400, "INVALID_REQUEST", "Invalid document ID.")


def _operation_id(value: str) -> str:
    if OPERATION_ID_PATTERN.fullmatch(value) is None:
        raise ApiError(400, "INVALID_REQUEST", "Invalid operation ID.")
    return value


def _query_int(value: str, schema: str) -> int:
    if re.fullmatch(r"[0-9]{1,16}", value) is None or not VALIDATORS[schema].is_valid(int(value)):
        raise ApiError(400, "INVALID_REQUEST", "Invalid revision or graph limit.")
    return int(value)


def _frontend_origins() -> list[str]:
    origins = [value.strip() for value in os.getenv("TRACERAG_FRONTEND_ORIGINS", "").split(",") if value.strip()]
    for value in origins:
        try:
            url = urlsplit(value)
            valid = (
                re.fullmatch(r"https?://[^\s/?#*\\]+", value) and url.hostname and not url.username
                and "@" not in url.netloc and url.port != 0
            )
        except ValueError:
            valid = False
        if not valid:
            raise ValueError("TRACERAG_FRONTEND_ORIGINS requires explicit HTTP(S) origins.")
    return origins


async def _body(request: Request, schema: str) -> dict:
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise ApiError(400, "INVALID_REQUEST", "Request requires application/json.")
    try:
        payload = json.loads((await request.body()).decode("utf-8"))
    except (ValueError, RecursionError) as exc:
        raise ApiError(400, "INVALID_REQUEST", "Request requires valid UTF-8 JSON.") from exc
    if not VALIDATORS[schema].is_valid(payload):
        raise ApiError(400, "INVALID_REQUEST", "Request body does not match the public contract.")
    return payload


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
    indexer: SnapshotIndexer,
    retrieval: CitationGenerator,
    ledger: LedgerGateway,
    config: HippoRagConfig,
    runtime_dir: Path,
    mode: Mode = "mock",
) -> FastAPI:
    """Expose the public routes using the supplied ports and runtime directory."""
    if mode not in ("mock", "fabric"):
        raise ValueError("Unsupported backend mode")

    store = DocumentStore(runtime_dir / "documents")
    indexes = SnapshotIndexes(runtime_dir / "indexes", store, indexer, config)
    workflow = Workflow(ledger, retrieval, config, store, indexes, mode)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            await run_in_threadpool(indexes.close)

    public_spec = json.loads((CONTRACT_DIR / "public.openapi.json").read_text(encoding="utf-8"))
    app = FastAPI(title=public_spec["info"]["title"], version=public_spec["info"]["version"], lifespan=lifespan)
    public_spec["paths"] = {
        path: public_spec["paths"][path]
        for path in (
            HEALTH_PATH, DOCUMENTS_PATH, PUBLISH_PATH, HISTORY_PATH, REVOKE_PATH, GRAPH_PATH, QUERY_PATH, VERIFY_PATH,
        )
    }
    app.openapi_schema = public_spec
    app.state.indexer = indexer
    app.state.retrieval = retrieval
    app.state.ledger = ledger
    app.state.config = config

    @app.middleware("http")
    async def redact_unexpected_errors(
        request: Request, call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        try:
            return await call_next(request)
        except Exception:
            logger.error("Unhandled backend error")
            return _error_response(500, "INTERNAL_ERROR", INTERNAL_ERROR_MESSAGE)

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        if exc.status == 500:
            return _error_response(500, "INTERNAL_ERROR", INTERNAL_ERROR_MESSAGE)
        return _error_response(exc.status, exc.code, exc.message)

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return _error_response(400, "INVALID_REQUEST", "Invalid request.")

    @app.exception_handler(HTTPException)
    async def handle_http_error(_request: Request, exc: HTTPException) -> JSONResponse:
        if exc.status_code == 500:
            return _error_response(500, "INTERNAL_ERROR", INTERNAL_ERROR_MESSAGE)
        errors: dict[int, tuple[ErrorCode, str]] = {
            401: ("UNAUTHORIZED", "Authentication required."),
            404: ("NOT_FOUND", "Resource not found."),
            405: ("INVALID_REQUEST", "Method not allowed."),
            503: ("DEPENDENCY_UNAVAILABLE", "Dependency is unavailable."),
        }
        code, message = errors.get(exc.status_code, ("INVALID_REQUEST", "Request could not be processed."))
        return _error_response(exc.status_code, code, message, headers=exc.headers)

    @app.get("/schemas.json", include_in_schema=False)
    def shared_schemas() -> JSONResponse:
        return JSONResponse(SCHEMAS, media_type="application/schema+json")

    @app.get(HEALTH_PATH)
    def health() -> dict[str, str]:
        return {"status": "ready", "mode": mode}

    @app.get(DOCUMENTS_PATH)
    def list_documents(as_of_revision: str | None = None) -> dict:
        revision = None if as_of_revision is None else _query_int(as_of_revision, "Revision")
        return asdict(workflow.list_documents(revision))

    @app.get(GRAPH_PATH)
    def knowledge_graph(as_of_revision: str | None = None, doc_id: str | None = None, limit: str = "100") -> dict:
        revision = None if as_of_revision is None else _query_int(as_of_revision, "Revision")
        if doc_id is not None:
            _validate_doc_id(doc_id)
        return asdict(workflow.knowledge_graph(revision, doc_id=doc_id, limit=_query_int(limit, "GraphLimit")))

    def publish_document(doc_id: str, payload: dict) -> dict[str, Any]:
        operation_id = _operation_id(payload["operation_id"])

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
        response = ledger_call(lambda: ledger.publish(
            doc_id,
            operation_id=operation_id,
            expected_version=None if expected is None else int(expected),
            content_hash=content_hash,
            source=source,
            depends_on=dependencies,
        ), write=True)
        _check_ledger_response(mode, response)
        return asdict(response)

    @app.post(PUBLISH_PATH, status_code=201)
    async def publish(doc_id: str, request: Request) -> dict[str, Any]:
        _validate_doc_id(doc_id)
        payload = await _body(request, "PublicPublishRequest")
        return await run_in_threadpool(publish_document, doc_id, payload)

    @app.get(HISTORY_PATH)
    def history(doc_id: str) -> dict[str, Any]:
        _validate_doc_id(doc_id)
        response = ledger_call(lambda: ledger.history(doc_id))
        _check_ledger_response(mode, response)
        return asdict(response)

    def revoke_document(key: VersionKey, operation_id: str, reason: str) -> dict:
        response = ledger_call(
            lambda: ledger.revoke(key, operation_id=operation_id, reason=reason), write=True,
        )
        _check_ledger_response(mode, response)
        return asdict(response)

    @app.post(REVOKE_PATH)
    async def revoke(doc_id: str, version: str, request: Request) -> dict:
        _validate_doc_id(doc_id)
        if re.fullmatch(r"[0-9]{1,16}", version) is None or not VALIDATORS["Version"].is_valid(int(version)):
            raise ApiError(400, "INVALID_REQUEST", "Invalid document version.")
        payload = await _body(request, "RevokeRequest")
        try:
            payload["reason"].encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ApiError(400, "INVALID_REQUEST", "Revocation reason must be valid UTF-8.") from exc
        return await run_in_threadpool(
            revoke_document, VersionKey(doc_id, int(version)),
            _operation_id(payload["operation_id"]), payload["reason"],
        )

    @app.post(QUERY_PATH)
    async def query(request: Request) -> dict:
        payload = await _body(request, "QueryRequest")
        question = payload["question"]
        try:
            question.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ApiError(400, "INVALID_REQUEST", "Question must be valid UTF-8.") from exc
        if not question.strip():
            raise ApiError(400, "INVALID_REQUEST", "Question must not be blank.")
        revision = payload.get("as_of_revision")
        return await run_in_threadpool(
            workflow.query, question, revision=None if revision is None else int(revision),
            top_k=int(payload.get("top_k", 5)),
        )

    @app.post(VERIFY_PATH)
    async def verify(request: Request) -> dict:
        payload = await _body(request, "VerifyRequest")
        ref = ref_from_json(payload["ref"])
        _validate_doc_id(ref.key.doc_id)
        if HASH_PATTERN.fullmatch(ref.chunk_hash) is None:
            raise ApiError(400, "INVALID_REQUEST", "Invalid chunk hash.")
        return await run_in_threadpool(workflow.verify, ref, int(payload["ledger_revision"]))

    origins = _frontend_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST"],
            allow_headers=["Content-Type"], expose_headers=[
                "X-TraceRAG-Knowledge-Mode", "X-TraceRAG-Retrieval-Mode", "X-TraceRAG-Generation-Mode",
            ],
        )
    return app
