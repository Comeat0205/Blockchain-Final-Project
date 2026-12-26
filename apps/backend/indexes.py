"""Select and build immutable, file-backed index views."""

import logging
import re
from concurrent.futures import Future, ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from typing import Callable, Protocol, TypeVar

from contracts.models import HippoRagConfig, IndexManifest, LedgerSnapshot, SharedIndex, VersionDigest

from .errors import ApiError
from .graph import GraphView
from .ports import SnapshotIndexer
from .storage import DocumentStore


logger = logging.getLogger(__name__)


def version_order(version: VersionDigest) -> tuple[str, int]:
    return version.key.doc_id, version.key.version


class _ManifestView(Protocol):
    @property
    def manifest(self) -> IndexManifest: ...


View = TypeVar("View", bound=_ManifestView)


def _check_view(index: _ManifestView, index_id: str, versions: tuple[VersionDigest, ...]) -> None:
    manifest = index.manifest
    if (
        manifest.index_id != index_id
        or not manifest.config_id
        or tuple(sorted(manifest.versions, key=version_order)) != versions
    ):
        raise ValueError("Manifest does not match the requested snapshot")


class SnapshotIndexes:
    def __init__(
        self, directory: Path, store: DocumentStore, indexer: SnapshotIndexer, config: HippoRagConfig
    ) -> None:
        self.directory = directory
        self.store = store
        self.indexer = indexer
        self.config = config
        self._lock = Lock()
        self._builds: dict[str, Future[None]] = {}
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="tracerag-index")

    def close(self) -> None:
        self._executor.shutdown(wait=True, cancel_futures=True)

    def get(self, snapshot: LedgerSnapshot) -> SharedIndex:
        return self._get_view(snapshot, self.indexer.load_index)

    def get_graph(self, snapshot: LedgerSnapshot) -> GraphView:
        loader = getattr(self.indexer, "load_graph", None)
        if loader is None:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Graph view is unavailable.")
        return self._get_view(snapshot, loader, rebuild_invalid=False)

    def _get_view(
        self, snapshot: LedgerSnapshot, load: Callable[[Path, HippoRagConfig], View], *,
        rebuild_invalid: bool = True,
    ) -> View:
        versions = tuple(sorted(
            (VersionDigest(record.key, record.content_hash) for record in snapshot.records),
            key=version_order,
        ))
        index_id = self.indexer.compute_index_id(versions, self.config)
        if re.fullmatch(r"[A-Za-z0-9_-]{1,128}", index_id) is None:
            raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Index provider returned an invalid ID.")
        path = self.directory / index_id
        with self._lock:
            build = self._builds.get(index_id)
            if build is not None:
                if not build.done():
                    raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Index view is building.")
                if build.exception() is not None:
                    del self._builds[index_id]
                    raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Index build failed.")
                del self._builds[index_id]
            if path.is_dir():
                try:
                    index = load(path, self.config)
                    _check_view(index, index_id, versions)
                    return index
                except (OSError, ValueError):
                    if not rebuild_invalid:
                        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Graph view is unavailable.") from None
            self._builds[index_id] = self._executor.submit(self._build, path, versions)
        raise ApiError(503, "DEPENDENCY_UNAVAILABLE", "Index view is not ready.")

    def _build(self, path: Path, versions: tuple[VersionDigest, ...]) -> None:
        try:
            documents = []
            for version in versions:
                raw = self.store.read(version.content_hash)
                if sha256(raw).hexdigest() != version.content_hash:
                    raise ValueError("Document hash mismatch")
                parsed = self.indexer.parse_document(version.key, raw, self.config)
                if parsed.digest != version:
                    raise ValueError("Parsed document digest mismatch")
                documents.append(parsed)
            self.directory.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=self.directory) as temporary:
                work = Path(temporary)
                staged = work / "index"
                staged.mkdir()
                manifest = self.indexer.build_index(documents, self.config, staged)
                loaded = self.indexer.load_index(staged, self.config)
                _check_view(loaded, path.name, versions)
                if loaded.manifest != manifest:
                    raise ValueError("Loaded manifest differs from built manifest")
                backup = work / "previous"
                if path.exists():
                    path.replace(backup)
                try:
                    staged.replace(path)
                except OSError:
                    if backup.exists():
                        backup.replace(path)
                    raise
        except Exception as exc:
            logger.warning("Index build failed for %s (%s)", path.name, type(exc).__name__)
            raise
