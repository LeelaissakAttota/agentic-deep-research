"""Exact-search parity and edge cases for the P2-03 vector-search optimization."""

from __future__ import annotations

import math
from pathlib import Path

import pytest

from deep_research.memory.embeddings import cosine
from deep_research.memory.vector_store import LocalVectorStore
from deep_research.rag.chunking import Chunk
from deep_research.rag.index import LocalIndex


def _reference(ids: list[str], vectors: list[list[float]], texts: list[str], query: list[float], k: int):
    """Original O(n log n) algorithm, retained only as a test oracle."""
    hits = []
    for i, v, t in zip(ids, vectors, texts):
        if len(v) == len(query):
            hits.append((i, cosine(query, v), t))
    hits.sort(key=lambda h: (-h[1], h[0]))
    return hits[: max(k, 0)]


def _store(items: list[tuple[str, list[float], str]]) -> LocalVectorStore:
    store = LocalVectorStore()
    store.upsert([i for i, _, _ in items], [v for _, v, _ in items], [t for _, _, t in items],
                 [{"index": n} for n in range(len(items))])
    return store


def test_exact_ranking_parity_many_vectors() -> None:
    vectors = [[float((i + j) % 7) / 7.0 for j in range(16)] for i in range(120)]
    ids = [f"id-{i:03d}" for i in range(len(vectors))]
    store = _store(list(zip(ids, vectors, ids)))
    query = [0.5] * 16
    for k in (1, 5, 10, 500):
        expected = _reference(ids, vectors, ids, query, k)
        actual = store.search(query, k)
        assert [(h.id, h.score, h.text) for h in actual] == expected


def test_top_k_and_empty_index() -> None:
    assert LocalVectorStore().search([1.0], 5) == []
    store = _store([("a", [1.0, 0.0], "ta"), ("b", [0.0, 1.0], "tb")])
    assert [h.id for h in store.search([1.0, 0.0], 1)] == ["a"]
    assert store.search([1.0, 0.0], 0) == []
    assert len(store.search([1.0, 0.0], 99)) == 2


def test_equal_score_tie_breaks_by_id() -> None:
    store = _store([("z", [1.0, 0.0], "tz"), ("a", [1.0, 0.0], "ta"), ("m", [1.0, 0.0], "tm")])
    assert [h.id for h in store.search([1.0, 0.0], 3)] == ["a", "m", "z"]


def test_single_item_and_metadata_preserved() -> None:
    store = LocalVectorStore()
    store.upsert(["only"], [[1.0, 2.0]], ["doc"], [{"kind": "report"}])
    hit = store.search([1.0, 2.0], 1)[0]
    assert (hit.id, hit.text, hit.metadata) == ("only", "doc", {"kind": "report"})
    assert hit.score == pytest.approx(1.0)


def test_large_candidate_set_and_repeated_execution() -> None:
    vectors = [[math.sin(i + j) for j in range(8)] for i in range(400)]
    ids = [f"v{i}" for i in range(len(vectors))]
    store = _store(list(zip(ids, vectors, ids)))
    query = [0.25] * 8
    first = store.search(query, 20)
    assert [(h.id, h.score) for h in first] == [(h.id, h.score) for h in store.search(query, 20)]


def test_dimension_mismatch_and_missing_vector() -> None:
    store = _store([("ok", [1.0, 0.0], "ok"), ("bad", [1.0], "bad")])
    assert [h.id for h in store.search([1.0, 0.0], 5)] == ["ok"]
    with pytest.raises(KeyError):
        store.search([1.0, 0.0, 0.0], 1)  # query length differs; no matching stored vector
        store._items["broken"] = {}  # noqa: SLF001 - deliberate malformed state for error semantics
        store.search([1.0, 0.0], 1)


def test_backward_compatibility_loaded_json_without_norm_cache(tmp_path: Path) -> None:
    store = LocalVectorStore(tmp_path, "legacy")
    store.upsert(["a", "b"], [[1.0, 0.0], [0.0, 1.0]], ["ta", "tb"], [{}, {}])
    reloaded = LocalVectorStore(tmp_path, "legacy")
    assert reloaded._norms == {}  # noqa: SLF001 - verify lazy cache population
    assert [h.id for h in reloaded.search([0.9, 0.1], 2)] == ["a", "b"]
    assert reloaded._norms  # noqa: SLF001


def test_persisted_upsert_replaces_vector_and_score() -> None:
    store = _store([("a", [1.0, 0.0], "old")])
    store.upsert(["a"], [[0.0, 1.0]], ["new"], [{"v": 2}])
    hits = store.search([1.0, 0.0], 1)
    assert hits[0].text == "new" and hits[0].score == pytest.approx(0.0)


def test_rag_local_index_top_k_parity(tmp_path: Path) -> None:
    import random

    index = LocalIndex(tmp_path, "parity-model")
    rng = random.Random(7)
    vectors = [[rng.random() for _ in range(8)] for _ in range(50)]
    chunks = []
    for i, vector in enumerate(vectors):
        chunks.append(Chunk(chunk_id=f"c{i}", run_id="r", ord=i, text=f"text {i}", citations=[],
                            doc_hash="h", section="", title="", kind="report"))
    index.replace_run("r", chunks, vectors)
    query = [0.5] * 8
    expected = sorted(((sum(a * b for a, b in zip(v, query)), i) for i, v in enumerate(vectors)),
                      reverse=True)[:10]
    actual = index.vector_search(query, 10, "r")
    assert [(round(score, 10), chunk.chunk_id) for (score, _), (chunk, _) in zip(expected, actual)] == [
        (round(score, 10), f"c{i}") for score, i in expected
    ]


def test_rag_local_index_run_filter_and_empty(tmp_path: Path) -> None:
    index = LocalIndex(tmp_path, "filter-model")
    assert index.vector_search([1.0], 5) == []
    chunks = [Chunk(chunk_id="a", run_id="r1", ord=0, text="t", citations=[], doc_hash="h",
                    section="", title="", kind="report")]
    index.replace_run("r1", chunks, [[1.0]])
    assert [c.chunk_id for c, _ in index.vector_search([1.0], 5, "r1")] == ["a"]
    assert index.vector_search([1.0], 5, "missing") == []
