"""Glue: index reports and answer hybrid queries for the follow-up chat and the Knowledge Base."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

from deep_research.memory.embeddings import Embedder
from deep_research.memory.reranker import CrossEncoderReranker, LexicalReranker, Reranker
from deep_research.rag.chunking import Chunk, chunk_report, report_hash
from deep_research.rag.config import RagSettings
from deep_research.rag.embedders import build_embedder, embeddings_ready
from deep_research.rag.hybrid import bm25_scores, rank_by, rrf
from deep_research.rag.index import ChunkIndex

log = logging.getLogger(__name__)
VECTOR_POOL = 50


def build_reranker(settings: RagSettings, injected: Reranker | None = None) -> Reranker | None:
    """Optional reranker for P2-04; ``off`` is the default and keeps the existing ranking."""
    if settings.rerank == "off":
        return None
    if injected is not None:
        return injected
    if settings.rerank == "lexical":
        return LexicalReranker()
    try:
        return CrossEncoderReranker(settings.rerank_model)
    except Exception as exc:  # noqa: BLE001 - optional model/weights may be unavailable offline
        log.warning("cross-encoder reranker unavailable (%s); using lexical fallback", type(exc).__name__)
        return LexicalReranker()


def _rerank_hits(reranker: Reranker, query: str, hits: list[Hit]) -> list[Hit]:
    """Reorder candidates by reranker score; invalid output falls back to input order."""
    if not hits:
        return []
    try:
        scores = reranker.score(query, [hit.chunk.text for hit in hits])
        if len(scores) != len(hits):
            raise ValueError("reranker score count mismatch")
        clean: list[float] = []
        for score in scores:
            value = float(score)
            if not math.isfinite(value):
                raise ValueError("non-finite reranker score")
            clean.append(value)
    except Exception as exc:  # noqa: BLE001 - a reranker failure must not corrupt retrieval
        log.warning("reranking failed (%s); using original ranking", type(exc).__name__)
        return hits
    order = sorted(range(len(hits)), key=lambda i: (-clean[i], i))
    return [hits[i] for i in order]


@dataclass
class Hit:
    chunk: Chunk
    score: float  # fused RRF score
    bm25: float
    cosine: float | None  # None when the chunk came only from BM25
    overlap: float  # share of query terms present in the chunk (0..1)
    graph: float = 0.0  # entity-graph score (0 when ADR_RAG_KG is off)


def _terms(text: str) -> set[str]:
    from deep_research.assistant.followup import terms

    return terms(text)


class RagService:
    def __init__(
        self, settings: RagSettings, embedder: Embedder, index: ChunkIndex, reason: str = "", reranker: Reranker | None = None
    ) -> None:
        self.settings = settings
        self.embedder = embedder
        self.index = index
        self.reason = reason
        self.reranker = build_reranker(settings, reranker)
        self.rerank_mode = "off" if self.reranker is None else getattr(self.reranker, "name", "custom")
        self.last_reindexed = False  # did the last index_report call (re)process the report?

    @property
    def label(self) -> str:
        kg = " + KG" if self.settings.kg else ""
        return f"hybrid BM25 + {self.embedder.name}{kg} on {self.index.name}"

    def index_report(self, run_id: str, report: dict[str, Any], *, title: str = "", force: bool = False) -> int:
        """(Re)index one report; returns chunks written, 0 when the stored copy is already current."""
        self.last_reindexed = False
        doc = report_hash(report)
        if not force and self.index.doc_hash(run_id) == doc:
            return 0
        chunks = chunk_report(run_id, report, title=title, chunk_words=self.settings.chunk_words, overlap_words=self.settings.overlap_words)
        vectors = self.embedder.embed([c.text for c in chunks]) if chunks else []
        self.index.replace_run(run_id, chunks, vectors, doc_hash=doc)  # hash stored even for 0 chunks
        self.last_reindexed = True
        return len(chunks)

    def search(self, query: str, k: int | None = None, run_id: str | None = None) -> list[Hit]:
        k = k or self.settings.top_k
        q = _terms(query)
        if not query.strip():
            return []
        pool = self.index.chunks(run_id)
        if not pool:
            return []
        by_id = {c.chunk_id: c for c in pool}
        ids = list(by_id)
        bm = bm25_scores(q, [sorted(_terms(by_id[i].text)) for i in ids])
        bm_of = dict(zip(ids, bm))
        vec_hits = self.index.vector_search(self.embedder.embed([query])[0], VECTOR_POOL, run_id)
        cos_of = {c.chunk_id: s for c, s in vec_hits if c.chunk_id in by_id}
        rankings = [rank_by(ids, bm), [c.chunk_id for c, _ in vec_hits if c.chunk_id in by_id]]
        graph_of: dict[str, float] = {}
        if self.settings.kg:
            # Step 4: third ranking from the entity graph of this (tenant-scoped) pool.
            from deep_research.rag.kg import build_entity_graph, graph_scores

            g_scores = graph_scores(query, build_entity_graph(pool), ids)
            graph_of = dict(zip(ids, g_scores))
            rankings.append(rank_by(ids, g_scores))
        fused = rrf(rankings)
        ranked = sorted(fused.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
        hits = [
            Hit(
                by_id[cid],
                score,
                bm_of.get(cid, 0.0),
                cos_of.get(cid),
                len(q & _terms(by_id[cid].text)) / len(q) if q else 0.0,
                graph_of.get(cid, 0.0),
            )
            for cid, score in ranked
        ]
        if self.reranker is None:
            return hits
        return _rerank_hits(self.reranker, query, hits)[:k]

    def supported(self, hit: Hit, min_overlap: float) -> bool:
        """Evidence gate for answering: semantically close or lexically matching, and cited."""
        close = hit.cosine is not None and hit.cosine >= self.settings.min_similarity
        return bool(hit.chunk.citations) and (close or hit.overlap >= min_overlap)


def build_service(settings: RagSettings | None = None, *, require_enabled: bool = True) -> RagService | None:
    """The configured service, or ``None`` (disabled / embeddings unavailable -> word-overlap fallback)."""
    settings = settings or RagSettings()
    if require_enabled and not settings.enabled:
        return None
    embedder = build_embedder(settings)
    if embedder is None:
        return None
    # Single authoritative backend policy: writers (dashboard, CLI, backfill,
    # follow-up) and the report step all resolve through open_grounded_index.
    # No legacy runtime-DDL index may be selected here. Imported lazily so the
    # shared policy is patchable at one place in tests.
    from deep_research.rag.pg_store import open_grounded_index

    index, reason = open_grounded_index(settings, embedder.name)
    return RagService(settings, embedder, index, reason)


def build_grounded_service(
    settings: RagSettings | None = None,
    *,
    session_id: str = "",
    engine: Any | None = None,
    require_enabled: bool = True,
    tenant_id: str | None = None,
) -> RagService | None:
    """RAG service resolved by the same policy as :func:`build_service`.

    Disabled config and unavailable embeddings return ``None`` without touching
    the network. Backend prerequisites are resolved by ``open_grounded_index``:
    ``pgvector`` mode fails closed with an actionable error; ``auto`` may use
    the local index and says so. Never reads a key from the shell.
    """
    settings = settings or RagSettings()
    if require_enabled and not settings.enabled:
        return None
    embedder = build_embedder(settings)
    if embedder is None:
        return None
    from deep_research.rag.pg_store import open_grounded_index

    index, reason = open_grounded_index(settings, embedder.name, session_id=session_id, engine=engine, tenant_id=tenant_id)
    return RagService(settings, embedder, index, reason)


def status(settings: RagSettings | None = None) -> dict[str, Any]:
    """What RAG would use here, without loading a model or touching the network."""
    settings = settings or RagSettings()
    ok, detail = embeddings_ready(settings)
    return {
        "enabled": settings.enabled,
        "embeddings_ready": ok,
        "embeddings": detail,
        "index": settings.index,
        "rerank": settings.rerank,
        "retrieval": ("hybrid BM25 + vector (RRF)" if settings.enabled and ok else "word overlap (fallback)"),
    }
