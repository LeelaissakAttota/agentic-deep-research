"""Grounded RAG retrieval keeps provenance and never promotes claims to verified."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from deep_research.memory.embeddings import Embedder
from deep_research.rag.chunking import chunk_report
from deep_research.rag.config import RagSettings
from deep_research.rag.index import LocalIndex
from deep_research.rag.service import RagService


class FakeEmbedder:
    """Deterministic vectors chosen to make the expected ranking unambiguous."""

    name = "fake-order"
    dimension = 2

    def __init__(self, vectors: dict[str, list[float]]) -> None:
        self.vectors = vectors

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            lowered = text.casefold()
            if lowered.startswith(("alpha source", "beta source")):
                out.append([0.0, 1.0])
            elif "alpha" in lowered:  # combined report chunk contains alpha, beta and gamma
                out.append([1.0, 0.0])
            elif "gamma" in lowered:
                out.append([0.7, 0.7])
            elif "beta" in lowered:
                out.append([0.0, 1.0])
            else:  # the query
                out.append([1.0, 0.0])
        return out


def settings(tmp_path: Path, **kw: Any) -> RagSettings:
    kw.setdefault("index", "local")
    return RagSettings(_env_file=None, index_dir=str(tmp_path / "idx"), **kw)  # type: ignore[call-arg]


def _report() -> dict[str, Any]:
    return {
        "content": (
            "## Findings\n"
            "signal alpha is documented here [1]. signal beta is documented here [2]. "
            "signal gamma is documented here [1] [2].\n"
        ),
        "citations": [
            {"number": 1, "title": "Alpha source", "url": "https://example.test/alpha", "excerpt": "signal alpha"},
            {"number": 2, "title": "Beta source", "url": "https://example.test/beta", "excerpt": "signal beta"},
        ],
        "claim_scores": [],
    }


def test_fake_embedder_retrieval_order_keeps_citations_and_source_urls(tmp_path: Path) -> None:
    report = _report()
    chunks = chunk_report("run-1", report, chunk_words=40, overlap_words=0)
    vectors = {
        "signal alpha": [1.0, 0.0],
        "signal beta": [0.0, 1.0],
        "signal gamma": [0.7, 0.7],
        "signal": [1.0, 0.0],
    }
    embedder: Embedder = FakeEmbedder(vectors)
    index = LocalIndex(tmp_path / "idx", embedder.name)
    rag = RagService(settings(tmp_path, enabled=True), embedder, index)  # type: ignore[arg-type]
    rag.index_report("run-1", report, force=True)

    vector_hits = index.vector_search(embedder.embed(["signal"])[0], 5)
    assert vector_hits and "alpha" in vector_hits[0][0].text.casefold()
    assert "source:" not in vector_hits[0][0].text.casefold()

    from deep_research.rag.grounding import retrieved_context

    context = retrieved_context(rag, "signal", session_id="run-1")
    assert context["enabled"] is True
    assert context["claims_verified_by_retrieval"] is False
    texts = [row["text"] for row in context["chunks"]]
    assert texts and any("alpha" in text.casefold() for text in texts)
    assert all(row["citations"] for row in context["chunks"])
    assert any(row["source_url"] == "https://example.test/alpha" for row in context["chunks"])
    assert any(row["source_url"] == "https://example.test/beta" for row in context["chunks"])
    assert len(chunks) >= len(context["chunks"])


def test_disabled_rag_reports_disabled_without_any_retrieval() -> None:
    from deep_research.rag.grounding import retrieved_context

    context = retrieved_context(None, "signal")
    assert context["enabled"] is False
    assert context["chunks"] == []
    assert "disabled" in context["reason"].lower()


def test_grounded_index_fails_closed_in_pgvector_mode_when_extension_is_unavailable(tmp_path: Path) -> None:
    """A-06: pgvector mode is strict; ``auto`` is the only explicit local fallback."""
    from deep_research.rag.index import LocalIndex
    from deep_research.rag.pg_store import RagStorageUnavailable, open_grounded_index

    class NoExtension:
        def connect(self) -> Any:
            raise RuntimeError("pgvector extension not installed")

    with pytest.raises(RagStorageUnavailable, match="Alembic revision 0002"):
        open_grounded_index(settings(tmp_path, index="pgvector", enabled=True), "m",
                            engine=NoExtension())

    index, reason = open_grounded_index(settings(tmp_path, index="auto", enabled=True), "m",
                                        engine=NoExtension())
    assert isinstance(index, LocalIndex)
    assert "using local index" in reason and "pgvector" in reason.lower()


def test_retrieved_context_never_changes_h5_verification_verdicts(tmp_path: Path) -> None:
    from deep_research.rag.grounding import attach_retrieved_context
    from deep_research.verification.citation_verification import build_citation_verification

    report: dict[str, Any] = {
        "content": "A retrieved chunk says the sky is green [1].",
        "citations": [{"number": 1, "url": "https://example.test/green", "title": "Retrieved", "excerpt": "sky is green"}],
        "verification": {"claims": [{"claim": "the sky is green", "citations": [1], "verdict": "unverified"}]},
        "claim_evidence_map": {"claims": []},
    }
    before = build_citation_verification(report)
    stub = RagService(settings(tmp_path, enabled=True), FakeEmbedder({"signal": [1.0, 0.0]}),
                      LocalIndex(tmp_path / "idx", "fake-order"))  # type: ignore[arg-type]
    after_report = attach_retrieved_context(report, stub, "signal", session_id="none")
    after = build_citation_verification(after_report)

    assert before["summary"] == after["summary"]
    assert after_report["retrieved_context"]["claims_verified_by_retrieval"] is False
    assert all(row["status"] == "unverified" for row in after["claims"])


def test_build_grounded_service_is_none_when_disabled() -> None:
    from deep_research.rag.service import build_grounded_service

    assert build_grounded_service(RagSettings(_env_file=None, enabled=False)) is None


def test_build_grounded_service_uses_migration_backed_index_when_available(tmp_path: Path, monkeypatch) -> None:
    import deep_research.rag.service as service_module
    from deep_research.rag.pg_store import open_grounded_index

    embedder = FakeEmbedder({})
    index = LocalIndex(tmp_path / "idx", embedder.name)
    monkeypatch.setattr(service_module, "build_embedder", lambda _settings: embedder)  # type: ignore[assignment]
    monkeypatch.setattr(open_grounded_index.__module__ + ".open_grounded_index",
                        lambda *a, **kw: (index, "test-store"))  # type: ignore[assignment]

    from deep_research.rag.service import build_grounded_service

    rag = build_grounded_service(settings(tmp_path, enabled=True), session_id="session-1")
    assert rag is not None and rag.index is index and rag.reason == "test-store"


def test_report_step_attaches_grounded_context_without_touching_verdicts(tmp_path: Path) -> None:
    from deep_research.core.agents.report_agent import maybe_attach_rag

    rag = RagService(settings(tmp_path, enabled=True), FakeEmbedder({"objective": [1.0, 0.0]}),
                     LocalIndex(tmp_path / "idx", "fake-order"))  # type: ignore[arg-type]
    report: dict[str, Any] = {"content": "unchanged", "verification": {"claims": []}}
    result = maybe_attach_rag(report, rag, "objective", session_id="session-1")
    assert result["content"] == "unchanged"
    assert result["retrieved_context"]["enabled"] is True
    assert result["retrieved_context"]["claims_verified_by_retrieval"] is False


def test_retrieved_context_does_not_reuse_session_id_as_run_filter() -> None:
    from deep_research.rag.grounding import retrieved_context

    seen: list[object] = []

    class StubRag:
        label = "stub"
        reason = "enabled"

        def search(self, query: str, k: int | None = None, run_id: str | None = None) -> list[object]:
            seen.append(run_id)
            return []

    context = retrieved_context(StubRag(), "query", session_id="session-1")  # type: ignore[arg-type]
    assert context["enabled"] is True
    assert seen == [None]


def test_schema_filters_recognise_index_and_column_children() -> None:
    from deep_research.persistence.schema import include_core_schema, include_rag_schema, rag_doc_chunks

    index = next(iter(rag_doc_chunks.indexes))
    column = rag_doc_chunks.c.session_id
    for obj in (index, column):
        assert include_rag_schema(obj, obj.name, "child", False, None) is True
        assert include_core_schema(obj, obj.name, "child", False, None) is False


def test_build_service_prefers_grounded_store_when_available(tmp_path: Path, monkeypatch) -> None:
    import deep_research.rag.pg_store as pg_store
    import deep_research.rag.service as service_module

    from deep_research.rag.pg_store import PgVectorStore

    embedder = FakeEmbedder({})
    index = PgVectorStore(object(), "probe")
    monkeypatch.setattr(service_module, "build_embedder", lambda _settings: embedder)  # type: ignore[assignment]
    monkeypatch.setattr(pg_store, "open_grounded_index", lambda *a, **kw: (index, "grounded"))  # type: ignore[assignment]

    rag = service_module.build_service(settings(tmp_path, enabled=True, index="auto"))
    assert rag is not None and rag.index is index and rag.reason == "grounded"


def test_production_builds_grounded_service_for_report_agent(monkeypatch) -> None:
    from deep_research.api import research_service

    sentinel = object()
    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", lambda: sentinel)
    assert research_service._rag_for_report_agent() is sentinel
