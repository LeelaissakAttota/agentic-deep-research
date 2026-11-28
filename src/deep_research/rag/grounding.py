"""Additive grounded context for the report/verification step.

Retrieved chunks are evidence candidates with their original ``[n]`` citations
and source URL. They are never written into verification verdicts: H5 still
requires the claim verifier to verify a claim, including one backed only by a
retrieved chunk.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from deep_research.rag.service import RagService


@dataclass(frozen=True)
class RetrievedChunk:
    text: str
    source_url: str
    citations: tuple[int, ...]
    score: float
    session_id: str
    run_id: str


def _row(hit: Any, session_id: str | None) -> dict[str, Any]:
    chunk = hit.chunk
    citations = tuple(int(n) for n in getattr(chunk, "citations", []) or [])
    return {
        "text": str(getattr(chunk, "text", "")),
        "source_url": str(getattr(chunk, "source_url", "") or ""),
        "citations": list(citations),
        "score": float(hit.score),
        "session_id": str(getattr(chunk, "session_id", "") or session_id or ""),
        "run_id": str(getattr(chunk, "run_id", "")),
    }


def retrieved_context(rag: RagService | None, query: str, *, session_id: str | None = None,
                      k: int | None = None) -> dict[str, Any]:
    """Return a bounded, additive context object; never mutates claim verdicts."""
    disabled = {"enabled": False, "reason": "RAG disabled (ADR_RAG_ENABLED=false)", "chunks": [],
                "claims_verified_by_retrieval": False}
    if rag is None:
        return disabled
    if not query or not query.strip():
        return {"enabled": True, "reason": "empty query", "chunks": [], "retrieval": rag.label,
                "claims_verified_by_retrieval": False}
    try:
        hits = rag.search(query, k=k, run_id=session_id)
    except Exception as exc:  # noqa: BLE001 - a retrieval failure degrades to no context
        return {"enabled": True, "reason": f"retrieval unavailable ({type(exc).__name__})", "chunks": [],
                "retrieval": rag.label, "claims_verified_by_retrieval": False}
    return {
        "enabled": True,
        "reason": getattr(rag, "reason", "") or "RAG enabled",
        "retrieval": rag.label,
        "chunks": [_row(hit, session_id) for hit in hits],
        "claims_verified_by_retrieval": False,
    }


def attach_retrieved_context(report: dict[str, Any], rag: RagService | None, query: str,
                             *, session_id: str | None = None) -> dict[str, Any]:
    """Attach grounded context to a report without touching its verification fields."""
    report["retrieved_context"] = retrieved_context(rag, query, session_id=session_id)
    return report
