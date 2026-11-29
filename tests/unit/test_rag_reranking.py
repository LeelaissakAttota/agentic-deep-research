"""Optional offline RAG reranking integration and quality evaluation (P2-04)."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from typing import Any

import pytest

from deep_research.memory.embeddings import HashingEmbedder
from deep_research.memory.reranker import LexicalReranker, Reranker
from deep_research.rag.chunking import Chunk
from deep_research.rag.config import RagSettings
from deep_research.rag.service import Hit, RagService, _rerank_hits, build_reranker


def settings(tmp_path: Path, **kw: Any) -> RagSettings:
    return RagSettings(_env_file=None, enabled=True, index="local", index_dir=str(tmp_path / "rag"), **kw)  # type: ignore[call-arg]


def _chunk(chunk_id: str, text: str, run_id: str = "r") -> Chunk:
    return Chunk(chunk_id=chunk_id, run_id=run_id, ord=0, text=text, citations=[], doc_hash="h",
                 section="", title="", kind="report")


class _Index:
    backend = "test"

    def __init__(self, chunks: list[Chunk]) -> None:
        self._chunks = chunks
        self.vectors: list[tuple[Chunk, float]] = []

    def chunks(self, run_id: str | None = None) -> list[Chunk]:
        return list(self._chunks)

    def vector_search(self, vector: list[float], k: int, run_id: str | None = None) -> list[tuple[Chunk, float]]:
        return list(self.vectors)

    def count(self) -> int:
        return len(self._chunks)


def _service(tmp_path: Path, chunks: list[Chunk], reranker: Reranker | None = None, **kw: Any) -> RagService:
    st = settings(tmp_path, **kw)
    return RagService(st, HashingEmbedder(64), _Index(chunks), "test", reranker=reranker)


def test_rerank_disabled_preserves_existing_order(tmp_path: Path) -> None:
    chunks = [_chunk("a", "battery"), _chunk("b", "solar battery")]
    service = _service(tmp_path, chunks)
    assert service.reranker is None and service.rerank_mode == "off"
    assert [h.chunk.chunk_id for h in service.search("solar battery")] == ["b", "a"]


def test_rerank_enabled_changes_order_and_preserves_metadata(tmp_path: Path) -> None:
    chunks = [_chunk("a", "unrelated"), _chunk("b", "solar battery storage")]
    service = _service(tmp_path, chunks, reranker=LexicalReranker(), rerank="lexical")
    service.index.vectors = [(chunks[0], 0.2), (chunks[1], 0.4)]  # type: ignore[attr-defined]
    hits = service.search("solar battery storage")
    assert [h.chunk.chunk_id for h in hits] == ["b", "a"]
    assert hits[0].chunk.text == "solar battery storage" and hits[0].bm25 >= 0.0


def test_factory_modes_and_cross_encoder_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    st_off = settings(tmp_path)
    assert build_reranker(st_off) is None
    assert isinstance(build_reranker(settings(tmp_path, rerank="lexical")), LexicalReranker)
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    assert isinstance(build_reranker(settings(tmp_path, rerank="cross_encoder")), LexicalReranker)
    mod = types.ModuleType("sentence_transformers")

    class _CE:
        def __init__(self, name: str) -> None:
            self.name = name

        def predict(self, pairs: list[tuple[str, str]]) -> list[float]:
            return [float(len(text)) for _, text in pairs]

    mod.CrossEncoder = _CE  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sentence_transformers", mod)
    assert build_reranker(settings(tmp_path, rerank="cross_encoder")).name.startswith("cross-encoder/")


def test_empty_candidates_and_duplicate_ids() -> None:
    reranker = LexicalReranker()
    assert _rerank_hits(reranker, "q", []) == []
    hits = [Hit(_chunk("same", "solar"), 1.0, 0.0, None, 1.0), Hit(_chunk("same", "solar battery"), 0.9, 0.0, None, 0.5)]
    ranked = _rerank_hits(reranker, "solar battery", hits)
    assert [h.chunk.text for h in ranked] == ["solar battery", "solar"]
    assert all(h.chunk.chunk_id == "same" and h.score >= 0.0 for h in ranked)


def test_equal_scores_keep_input_order() -> None:
    class _Tie:
        name = "tie"

        def score(self, query: str, texts: list[str]) -> list[float]:
            return [1.0] * len(texts)

    hits = [Hit(_chunk("z", "z"), 1.0, 0.0, None, 0.0), Hit(_chunk("a", "a"), 1.0, 0.0, None, 0.0)]
    assert [h.chunk.chunk_id for h in _rerank_hits(_Tie(), "q", hits)] == ["z", "a"]


def test_lexical_fallback_and_reranker_failure_safe(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Broken:
        name = "broken"

        def score(self, query: str, texts: list[str]) -> list[float]:
            raise RuntimeError("model failed")

    class _BadOutput:
        name = "bad"

        def score(self, query: str, texts: list[str]) -> list[float]:
            return [float("nan")] * len(texts)

    hits = [Hit(_chunk("a", "solar"), 1.0, 0.0, None, 0.0), Hit(_chunk("b", "battery"), 0.9, 0.0, None, 0.0)]
    assert [h.chunk.chunk_id for h in _rerank_hits(_Broken(), "q", hits)] == ["a", "b"]
    assert [h.chunk.chunk_id for h in _rerank_hits(_BadOutput(), "q", hits)] == ["a", "b"]
    # Force the optional model to be unavailable so this test does not depend
    # on whether the `rag`/model extras happen to be installed.
    import deep_research.rag.service as service_module

    def unavailable(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("weights unavailable")

    monkeypatch.setattr(service_module, "CrossEncoderReranker", unavailable)
    fallback = build_reranker(settings(Path("data") / "tmp", rerank="cross_encoder"))
    assert fallback is not None and fallback.name == "lexical"


def test_service_survives_injected_reranker_exception(tmp_path: Path) -> None:
    class _Broken:
        name = "broken"

        def score(self, query: str, texts: list[str]) -> list[float]:
            raise ValueError("bad")

    service = _service(tmp_path, [_chunk("a", "solar"), _chunk("b", "battery")], reranker=_Broken(), rerank="lexical")
    assert service.search("solar")[0].chunk.chunk_id == "a"


# --- Controlled offline quality evaluation ----------------------------------------------------
QUERIES: dict[str, tuple[str, dict[str, float]]] = {
    "solar battery": ("solar battery reliability evidence", {"solar": 1.0, "other": 0.0}),
    "heat pump cost": ("heat pump installation cost savings", {"cost": 1.0, "other": 0.0}),
}


def _metrics(ranking: list[str], relevant: set[str], k: int) -> dict[str, float]:
    top = ranking[:k]
    hits = [1.0 if item in relevant else 0.0 for item in top]
    precision = sum(hits) / k
    recall = sum(hits) / len(relevant) if relevant else 0.0
    rr = 0.0
    for position, hit in enumerate(hits, start=1):
        if hit:
            rr = 1.0 / position
            break
    return {"precision@k": precision, "recall@k": recall, "mrr": rr}


def test_reranking_quality_evaluation_and_no_content_logs(tmp_path: Path, caplog: Any) -> None:
    """Controlled dataset; original vs lexical reranking. Metrics are recorded, not asserted as improvement."""
    from deep_research.rag.hybrid import bm25_scores, rank_by

    results: dict[str, dict[str, dict[str, float]]] = {}
    for label, (query, relevance) in QUERIES.items():
        chunks = [
            _chunk("solar", "solar battery reliability evidence"),
            _chunk("cost", "heat pump installation cost savings"),
            _chunk("other", "quantum networking overview"),
        ]
        terms = set(query.split())
        bm = bm25_scores(terms, [sorted(text.split()) for text in [c.text for c in chunks]])
        original = rank_by([c.chunk_id for c in chunks], bm)
        hits = [Hit(c, 1.0, 0.0, None, 0.0) for c in chunks]
        reranked = [h.chunk.chunk_id for h in _rerank_hits(LexicalReranker(), query, hits)]
        relevant = {key for key, value in relevance.items() if value}
        results[label] = {"original": _metrics(original, relevant, 2), "reranked": _metrics(reranked, relevant, 2)}
    assert set(results) == set(QUERIES)
    for value in results.values():
        assert set(value["original"]) == {"precision@k", "recall@k", "mrr"}
        assert 0.0 <= value["original"]["precision@k"] <= 1.0
        assert 0.0 <= value["reranked"]["mrr"] <= 1.0
    with caplog.at_level("WARNING"):
        _rerank_hits(_BrokenReranker(), "solar battery", [Hit(_chunk("a", "secret-document-content"), 1.0, 0.0, None, 0.0)])
    assert "secret-document-content" not in caplog.text


class _BrokenReranker:
    name = "broken"

    def score(self, query: str, texts: list[str]) -> list[float]:
        raise RuntimeError("model failed")
