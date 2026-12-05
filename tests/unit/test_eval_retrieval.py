"""Offline retrieval evaluation: metric maths, fixture integrity, determinism and end-to-end CLI."""

from __future__ import annotations

import json
import math
import runpy
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "retrieval_eval"
EV: dict[str, Any] = runpy.run_path(str(ROOT / "scripts" / "eval_retrieval.py"), run_name="eval_retrieval_test")
METRIC_NAMES = {"recall@5", "recall@10", "mrr@10", "ndcg@10"}


def test_metric_functions_on_hand_computed_cases() -> None:
    recall_at_k = EV["recall_at_k"]
    reciprocal_rank = EV["reciprocal_rank"]
    ndcg_at_k = EV["ndcg_at_k"]

    assert recall_at_k(["a", "b", "c", "d"], {"a", "e"}, 3) == 0.5
    assert recall_at_k(["a", "b", "c", "d"], {"a", "e"}, 4) == 0.5
    assert recall_at_k(["a", "b", "c", "d"], {"a", "c"}, 3) == 1.0
    assert recall_at_k(["a"], set(), 1) == 0.0
    assert reciprocal_rank(["a", "b", "c"], {"b"}, 10) == 0.5
    assert reciprocal_rank(["a", "b", "c"], {"b"}, 1) == 0.0
    assert reciprocal_rank(["a"], {"a"}, 10) == 1.0

    grades = {"a": 3, "b": 1}
    assert ndcg_at_k(["a", "b"], grades, 2) == pytest.approx(1.0)
    # Reversed: DCG = 1 + 7/log2(3), ideal DCG = 7 + 1/log2(3).
    assert ndcg_at_k(["b", "a"], grades, 2) == pytest.approx((1.0 + 7.0 / math.log2(3)) / (7.0 + 1.0 / math.log2(3)))
    assert ndcg_at_k(["b", "a"], grades, 1) == pytest.approx(1.0 / 7.0)
    assert ndcg_at_k([], {}, 10) == 0.0
    assert ndcg_at_k(["unjudged"], {}, 10) == 0.0


def test_score_ranking_treats_grade_zero_as_not_relevant() -> None:
    scores = EV["score_ranking"](["a", "b"], {"a": 3, "b": 0})
    assert set(scores) == METRIC_NAMES
    assert scores == {"recall@5": 1.0, "recall@10": 1.0, "mrr@10": 1.0, "ndcg@10": 1.0}


def test_every_qrel_id_exists_in_corpus_and_queries() -> None:
    corpus, queries, qrels = EV["load_fixture"](FIXTURE)
    doc_ids = {row["doc_id"] for row in corpus}
    query_ids = {row["qid"] for row in queries}
    assert (len(corpus), len(queries)) == (30, 15)
    assert len(doc_ids) == len(corpus) and len(query_ids) == len(queries)
    assert set(qrels) == query_ids
    assert len({row["topic"] for row in corpus}) == 4
    assert {"paraphrase", "exact_term"} <= {row["type"] for row in queries}
    for grades in qrels.values():
        assert set(grades) <= doc_ids
        assert any(grade >= 1 for grade in grades.values())


def test_load_fixture_rejects_unknown_qrel_document(tmp_path: Path) -> None:
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "corpus.json").write_text('[{"doc_id": "d1", "title": "t", "text": "x"}]', encoding="utf-8")
    (bad / "queries.json").write_text('[{"qid": "q1", "query": "x"}]', encoding="utf-8")
    (bad / "qrels.json").write_text('{"q1": {"missing": 1}}', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown document"):
        EV["load_fixture"](bad)


def test_evaluate_is_deterministic() -> None:
    assert EV["evaluate"](FIXTURE) == EV["evaluate"](FIXTURE)


def test_evaluate_scores_every_mode_or_reports_skip() -> None:
    result = EV["evaluate"](FIXTURE)
    for mode in ("bm25", "vector", "hybrid"):
        assert set(result["metrics"][mode]) == METRIC_NAMES
    assert "graphrag" in result["metrics"] or "graphrag" in result["skipped"]
    assert len(result["per_query"]) == result["queries"]
    assert all({"bm25", "vector", "hybrid"} <= set(row["metrics"]) for row in result["per_query"])
    assert result["embedder"] == "hashing-256" and result["seed"] == 0


def test_script_runs_end_to_end(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "nested" / "result.json"
    assert EV["main"](["--fixture", str(FIXTURE), "--out", str(out)]) == 0
    table = capsys.readouterr().out
    assert "| Mode | recall@5 | recall@10 | MRR@10 | nDCG@10 |" in table
    for mode in ("bm25", "vector", "hybrid"):
        assert f"| {mode} |" in table
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert (payload["documents"], payload["queries"]) == (30, 15)
    assert set(payload["metrics"]) >= {"bm25", "vector", "hybrid"}
