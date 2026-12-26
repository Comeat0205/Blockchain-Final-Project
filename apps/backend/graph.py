"""Build a public graph projection from persisted and verified fact sources."""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from contracts.models import (
    Chunk, EvidenceRef, GraphEdge, GraphNode, HippoRagConfig, IndexManifest,
    KnowledgeGraphResponse, LedgerSnapshot, VerifiedEvidence,
)

from .evidence import EvidenceVerifier


@dataclass(frozen=True)
class SourcedFact:
    triple: tuple[str, str, str]
    chunks: tuple[Chunk, ...]


@dataclass(frozen=True)
class GraphView:
    manifest: IndexManifest
    facts: tuple[SourcedFact, ...]


def load_hipporag_graph(path: Path, config: HippoRagConfig) -> GraphView:
    from services.knowledge_service.indexing import identity, loader, mapping, store

    if store.read_json(path / store.CONFIG_NAME) != identity.config_payload(config):
        raise ValueError("Graph configuration mismatch")
    try:
        manifest = loader.manifest_from_payload(store.read_json(path / store.MANIFEST_NAME))
        if manifest.config_id != identity.compute_config_id(config):
            raise ValueError("Graph manifest configuration mismatch")
        source_map = mapping.validate_source_map(store.read_json(path / store.SOURCE_MAP_NAME), manifest.versions)
        payload = store.read_json(path / store.FACT_SOURCES_NAME)
        loader.validate_fact_sources(payload, source_map, manifest.versions)
    except (KeyError, TypeError, RecursionError):
        raise ValueError("Invalid graph artifact") from None
    facts = []
    for fact in payload["facts"]:
        triple = fact.get("triple")
        if not isinstance(triple, list) or len(triple) != 3 or any(
            not isinstance(part, str) or not part.strip() for part in triple
        ):
            raise ValueError("Invalid graph triple")
        for part in triple:
            part.encode("utf-8")
        chunks = tuple(
            mapping.chunk_from_record(source_map["chunks_by_id"][source["chunk_id"]])
            for source in fact["sources"]
        )
        facts.append(SourcedFact((triple[0], triple[1], triple[2]), chunks))
    return GraphView(manifest, tuple(facts))


def _id(prefix: str, *parts: str) -> str:
    encoded = json.dumps(parts, ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return f"{prefix}-{sha256(encoded).hexdigest()}"


def project_graph(
    snapshot: LedgerSnapshot, view: GraphView, verifier: EvidenceVerifier, *, doc_id: str | None, limit: int,
) -> KnowledgeGraphResponse:
    sources: dict[tuple[str, str, str], set[Chunk]] = {}
    for fact in view.facts:
        sources.setdefault(fact.triple, set()).update(fact.chunks)

    verified: dict[Chunk, bool] = {}
    edges = []
    nodes: dict[str, GraphNode] = {}
    truncated = False
    for triple in sorted(sources, key=lambda value: _id("edge", *value)):
        chunks = sorted(sources[triple], key=lambda chunk: chunk.ref.chunk_id)
        if doc_id is not None and not any(chunk.ref.key.doc_id == doc_id for chunk in chunks):
            continue
        refs: dict[str, EvidenceRef] = {}
        for chunk in chunks:
            if chunk not in verified:
                result = verifier.verify(chunk.ref, candidate_text=chunk.text)
                verified[chunk] = isinstance(result, VerifiedEvidence)
            if verified[chunk]:
                refs[chunk.ref.chunk_id] = chunk.ref
        if not refs or (doc_id is not None and not any(ref.key.doc_id == doc_id for ref in refs.values())):
            continue
        if len(edges) == limit:
            truncated = True
            break
        subject, predicate, target = triple
        source_id, target_id = _id("node", subject), _id("node", target)
        nodes[source_id] = GraphNode(source_id, subject)
        nodes[target_id] = GraphNode(target_id, target)
        edges.append(GraphEdge(_id("edge", *triple), source_id, target_id, predicate, tuple(refs.values())))
    return KnowledgeGraphResponse(
        snapshot.mode, snapshot.ledger_revision, tuple(nodes[key] for key in sorted(nodes)), tuple(edges), truncated,
    )
