"""Launch Fabric and B's HippoRAG index with mock or real answer generation."""

import pickle
from pathlib import Path
from typing import Sequence

import httpx
from fastapi import FastAPI

from contracts.models import HippoRagConfig, IndexManifest, RankedChunk, SharedIndex
from services.knowledge_service.indexing import api as indexing

from .bailian_config import bailian_api_key, load_bailian_settings
from .errors import ApiError
from .fabric_app import create_fabric_backend
from .graph import load_hipporag_graph


class _RankedView:
    def __init__(
        self, index: SharedIndex, errors: tuple[type[Exception], ...],
    ) -> None:
        self._index = index
        self._errors = errors

    @property
    def manifest(self) -> IndexManifest:
        return self._index.manifest

    def rank(self, question: str, *, limit: int) -> Sequence[RankedChunk]:
        try:
            # B expands passages with identical text to each versioned source.
            return self._index.rank(question, limit=limit)[:limit]
        except self._errors:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "HippoRAG retrieval is unavailable.") from None


class HippoRAGIndexer:
    """Delegate index operations to B and translate runtime errors at A's boundary."""

    compute_index_id = staticmethod(indexing.compute_index_id)
    parse_document = staticmethod(indexing.parse_document)
    build_index = staticmethod(indexing.build_index)
    load_graph = staticmethod(load_hipporag_graph)

    def __init__(self) -> None:
        from hipporag.utils.state_utils import StateConsistencyError
        from openai import OpenAIError
        from tenacity import RetryError

        self._model_errors = (OpenAIError, httpx.RequestError, RetryError)
        self._state_errors = (StateConsistencyError, pickle.UnpicklingError, EOFError)

    def load_index(self, index_dir: Path, config: HippoRagConfig) -> SharedIndex:
        try:
            index = indexing.load_index(index_dir, config)
        except self._model_errors:
            # A model outage does not invalidate or trigger rebuilding a published view.
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "HippoRAG model service is unavailable.") from None
        except self._state_errors:
            raise ValueError("Invalid HippoRAG index artifacts") from None
        if index.manifest.config_id != indexing.compute_config_id(config):
            raise ValueError("HippoRAG index configuration does not match")
        return _RankedView(index, (*self._model_errors, *self._state_errors, OSError, ValueError))


def create_hipporag_app(*, transport: httpx.BaseTransport | None = None) -> FastAPI:
    settings = load_bailian_settings()
    return create_fabric_backend(
        HippoRAGIndexer(), retrieval_mode="hipporag", transport=transport, settings=settings,
    )


def create_full_app(*, transport: httpx.BaseTransport | None = None) -> FastAPI:
    from services.knowledge_service.retrieval.strategy import Retrieval

    settings = load_bailian_settings()
    bailian_api_key()
    return create_fabric_backend(
        HippoRAGIndexer(), retrieval_mode="hipporag", transport=transport, settings=settings,
        retrieval=Retrieval(settings[0], mode="full"),
    )
