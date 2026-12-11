"""FV-06: real-world (BEIR SciFact) retrieval benchmark -- fixtures, metrics, determinism, schema."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "bench_retrieval_real.py"
FIXTURE = ROOT / "tests" / "fixtures" / "real_retrieval" / "v1"
RESULT_PATH = ROOT / "docs" / "benchmarks" / "results" / "retrieval_real.json"
ROW_KEYS = {
    "capability",
    "metric",
    "value",
    "unit",
    "higher_is_better",
    "fixture",
    "status",
    "reason",
}
QUALITY_METRICS = {"p@5", "p@10", "r@5", "r@10", "mrr@10", "ndcg@10", "evidence_coverage@10"}


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("bench_retrieval_real_under_test", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_module()


def _doc(doc_id: str, text: str = "alpha beta gamma delta") -> dict[str, Any]:
    return {
        "doc_id": doc_id,
        "title": f"Title {doc_id}",
        "url": f"https://pubmed.ncbi.nlm.nih.gov/{doc_id}/",
        "doi": None,
        "doc_type": "scientific_abstract",
        "publication": {"pmid": doc_id, "source": "PubMed", "year": None},
        "text": text,
        "provenance": {"dataset": "beir-scifact", "original_id": doc_id, "subset_version": "v1"},
        "license": "ODC-By 1.0",
        "license_source": "https://github.com/allenai/scifact/blob/master/LICENSE.md",
        "attribution": "Wadden et al., EMNLP 2020, arXiv:2004.14974; modified derivative seed 20261206",
    }


def _query(qid: str, text: str = "alpha beta") -> dict[str, Any]:
    return {
        "qid": qid,
        "query": text,
        "provenance": {"dataset": "beir-scifact", "original_id": qid, "subset_version": "v1"},
        "license": "CC BY 4.0",
        "license_source": "https://github.com/allenai/scifact/blob/master/LICENSE.md",
        "attribution": "Wadden et al., EMNLP 2020, arXiv:2004.14974; modified derivative seed 20261206",
    }


def _label(grade: int, source: str = "human") -> dict[str, Any]:
    return {"grade": grade, "label_source": source, "original_grade": grade}


def _write_fixture(
    directory: Path,
    corpus: list[dict[str, Any]],
    queries: list[dict[str, Any]],
    qrels: dict[str, Any],
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "corpus.json").write_text(json.dumps(corpus), encoding="utf-8")
    (directory / "queries.json").write_text(json.dumps(queries), encoding="utf-8")
    (directory / "qrels.json").write_text(json.dumps(qrels), encoding="utf-8")
    return directory


def _assert_schema(payload: dict[str, Any]) -> None:
    assert set(payload) == {"suite", "generated_at", "git_sha", "env", "results"}
    assert payload["suite"] == "retrieval-real"
    assert isinstance(payload["git_sha"], str) and payload["git_sha"]
    assert set(payload["env"]) == {"os", "python"}
    assert isinstance(payload["results"], list) and payload["results"]
    for row in payload["results"]:
        assert set(row) == ROW_KEYS
        assert row["capability"] in {"bm25", "vector", "hybrid", "graphrag"}
        assert isinstance(row["metric"], str) and row["metric"]
        assert isinstance(row["fixture"], str) and row["fixture"]
        assert isinstance(row["unit"], str) and row["unit"] in {"ratio", "ms"}
        assert isinstance(row["higher_is_better"], bool)
        assert row["status"] in {"measured", "skipped"}
        if row["status"] == "measured":
            assert isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
            assert row["reason"] is None
        else:
            assert row["value"] is None
            assert isinstance(row["reason"], str) and row["reason"]


def test_missing_labels_are_rejected(tmp_path: Path) -> None:
    directory = _write_fixture(tmp_path / "no-qrels", [_doc("d1")], [_query("q1")], {})
    with pytest.raises(ValueError, match="missing labels"):
        bench.load_fixture(directory)

    directory = _write_fixture(tmp_path / "no-grade", [_doc("d1")], [_query("q1")], {"q1": {"d1": {"label_source": "human"}}})
    with pytest.raises(ValueError, match="missing labels"):
        bench.load_fixture(directory)

    directory = _write_fixture(tmp_path / "no-query", [_doc("d1")], [_query("q1"), _query("q2")], {"q1": {"d1": _label(1)}})
    with pytest.raises(ValueError, match="without human labels"):
        bench.load_fixture(directory)


def test_duplicate_doc_ids_are_rejected(tmp_path: Path) -> None:
    directory = _write_fixture(tmp_path, [_doc("d1"), _doc("d1")], [_query("q1")], {"q1": {"d1": _label(1)}})
    with pytest.raises(ValueError, match="duplicate doc_id"):
        bench.load_fixture(directory)


@pytest.mark.parametrize(
    "mutate,match",
    [
        (lambda row: row.pop("license"), "missing metadata"),
        (lambda row: row.update(publication="not-an-object"), "publication"),
        (lambda row: row.update(doi=17), "doi"),
        (lambda row: row.update(text="   "), "text"),
    ],
)
def test_invalid_metadata_is_rejected(tmp_path: Path, mutate: Any, match: str) -> None:
    row = _doc("d1")
    mutate(row)
    directory = _write_fixture(tmp_path, [row], [_query("q1")], {"q1": {"d1": _label(1)}})
    with pytest.raises(ValueError, match=match):
        bench.load_fixture(directory)


def test_agent_proposed_labels_are_stored_separately(tmp_path: Path) -> None:
    directory = _write_fixture(
        tmp_path,
        [_doc("d1"), _doc("d2")],
        [_query("q1")],
        {"q1": {"d1": _label(1), "d2": _label(2, "agent-proposed")}},
    )
    fixture = bench.load_fixture(directory)
    assert fixture["qrels"] == {"q1": {"d1": 1}}
    assert fixture["agent_proposed"]["q1"]["d2"]["grade"] == 2
    with pytest.raises(ValueError, match="invalid label_source"):
        _write_fixture(directory, [_doc("d1")], [_query("q1")], {"q1": {"d1": _label(1, "unknown")}})
        bench.load_fixture(directory)


def test_empty_query_set_does_not_divide_by_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        bench,
        "load_fixture",
        lambda directory: {
            "corpus": [_doc("d1")],
            "queries": [],
            "qrels": {},
            "agent_proposed": {},
        },
    )
    result = bench.evaluate(FIXTURE, measure_latency=True)
    assert result["queries"] == 0
    assert all(value == 0.0 for metrics in result["metrics"].values() for value in metrics.values())
    assert all(value == 0.0 for lat in result["latency_ms"].values() for value in lat.values())


def test_metric_functions_on_hand_computed_cases() -> None:
    assert bench.precision_at_k(["a", "b", "x"], {"a", "b"}, 3) == pytest.approx(2 / 3)
    assert bench.precision_at_k([], {"a"}, 5) == 0.0
    assert bench.recall_at_k(["a", "b", "c"], {"a", "d"}, 3) == 0.5
    assert bench.recall_at_k(["a"], set(), 1) == 0.0
    assert bench.reciprocal_rank(["x", "b", "c"], {"b"}, 10) == 0.5
    assert bench.reciprocal_rank(["b"], {"b"}, 1) == 1.0
    assert bench.ndcg_at_k(["a", "b"], {"a": 3, "b": 1}, 2) == pytest.approx(1.0)
    assert bench.ndcg_at_k(["b", "a"], {"a": 3, "b": 1}, 2) == pytest.approx((1.0 + 7.0 / math.log2(3)) / (7.0 + 1.0 / math.log2(3)))
    assert bench.percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert bench.percentile([0.0, 10.0, 20.0, 30.0, 40.0], 0.95) == pytest.approx(38.0)
    with pytest.raises(ValueError):
        bench.percentile([], 0.5)


def test_real_fixture_integrity_and_provenance() -> None:
    fixture = bench.load_fixture(FIXTURE)
    corpus, queries, qrels = fixture["corpus"], fixture["queries"], fixture["qrels"]
    assert (len(corpus), len(queries)) == (200, 60)
    assert 100 <= len(corpus) <= 300 and 50 <= len(queries) <= 100
    assert fixture["agent_proposed"] == {}
    license_source = "https://github.com/allenai/scifact/blob/master/LICENSE.md"
    assert all(row["license"] == "ODC-By 1.0" for row in corpus)
    assert all(row["license_source"] == license_source and "arXiv:2004.14974" in row["attribution"] for row in corpus)
    assert all(row["license"] == "CC BY 4.0" for row in queries)
    assert all(row["license_source"] == license_source and "modified derivative" in row["attribution"] for row in queries)
    for row in corpus:
        assert row["doc_type"] == "scientific_abstract"
        assert row["url"] == f"https://pubmed.ncbi.nlm.nih.gov/{row['doc_id']}/"
        assert row["doi"] is None  # BEIR provides no DOI; never fabricated
        assert row["publication"]["pmid"] == row["doc_id"]
        assert row["provenance"]["dataset"] == "beir-scifact"
        assert row["text"].strip()
    for grades in qrels.values():
        assert grades and all(0 <= grade <= 3 for grade in grades.values())
    raw = json.loads((FIXTURE / "qrels.json").read_text(encoding="utf-8"))
    for grades in raw.values():
        assert all(label["label_source"] == "human" and label["grade"] == label["original_grade"] for label in grades.values())
        assert all(label["license"] == "CC BY 4.0" and label["license_source"] == license_source for label in grades.values())
    for name in ("ids.json", "agent_proposed.json"):
        meta = json.loads((FIXTURE / name).read_text(encoding="utf-8"))["_provenance"]
        assert meta["modified_derivative"] is True and meta["seed"] == 20261206
        assert meta["licenses"] == {
            "claims_and_annotations": "CC BY 4.0",
            "abstracts_from_s2orc": "ODC-By 1.0",
            "scifact_code": "Apache 2.0",
            "beir_packaging_code": "Apache 2.0",
        }
        assert meta["license_source"] == license_source
        assert "arXiv:2004.14974" in meta["attribution"]


def test_checksums_match_versioned_files() -> None:
    lines = (FIXTURE / "checksums.sha256").read_text(encoding="utf-8").splitlines()
    assert lines and "scifact.zip" in lines[0]
    for line in lines[1:]:
        digest, name = line.split("  ", 1)
        actual = hashlib.sha256((FIXTURE / name).read_bytes()).hexdigest()
        assert digest == actual
    ids = json.loads((FIXTURE / "ids.json").read_text(encoding="utf-8"))
    assert ids["queries"] == [row["qid"] for row in json.loads((FIXTURE / "queries.json").read_text(encoding="utf-8"))]
    assert set(ids["qrel_doc_ids"]) <= {row["doc_id"] for row in json.loads((FIXTURE / "corpus.json").read_text(encoding="utf-8"))}


def test_evaluate_scores_all_modes_or_reports_skip() -> None:
    result = bench.evaluate(measure_latency=True)
    assert (result["documents"], result["queries"]) == (200, 60)
    assert result["embedder"] == "hashing-256" and result["seed"] == 20261206
    for mode in ("bm25", "vector", "hybrid", "graphrag"):
        assert mode in result["metrics"] or mode in result["skipped"]
    for mode, metrics in result["metrics"].items():
        assert set(metrics) == QUALITY_METRICS
        assert set(result["latency_ms"][mode]) == {"p50", "p95"}
        assert all(0.0 <= value <= 1.0 for value in metrics.values())
        assert 0.0 <= result["latency_ms"][mode]["p50"] <= result["latency_ms"][mode]["p95"]


def test_two_runs_produce_identical_quality_numbers() -> None:
    first = bench.evaluate(measure_latency=False)
    second = bench.evaluate(measure_latency=False)
    assert first == second  # wall-clock latency is opt-in and excluded by design
    for mode in first["metrics"]:
        assert first["metrics"][mode] == second["metrics"][mode]


def test_main_twice_writes_identical_quality_rows(tmp_path: Path) -> None:
    outputs = [tmp_path / "a.json", tmp_path / "b.json"]
    for output in outputs:
        assert bench.main(["--output", str(output)]) == 0
        _assert_schema(json.loads(output.read_text(encoding="utf-8")))
    payloads = [json.loads(output.read_text(encoding="utf-8")) for output in outputs]
    quality = [
        [
            (row["capability"], row["metric"], row["value"], row["status"], row["reason"], row["fixture"])
            for row in payload["results"]
            if row["unit"] == "ratio"
        ]
        for payload in payloads
    ]
    assert quality[0] == quality[1] and quality[0]
    assert {row["metric"] for row in payloads[0]["results"] if row["unit"] == "ratio"} == QUALITY_METRICS


def test_committed_result_file_matches_schema() -> None:
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    _assert_schema(payload)
    modes = {row["capability"] for row in payload["results"]}
    assert modes == {"bm25", "vector", "hybrid", "graphrag"}
    assert any(row["status"] == "measured" for row in payload["results"])
    assert all("human qrels" in row["fixture"] for row in payload["results"])
    assert all(
        "CC BY 4.0" in row["fixture"]
        and "ODC-By 1.0" in row["fixture"]
        and "https://github.com/allenai/scifact/blob/master/LICENSE.md" in row["fixture"]
        and "arXiv:2004.14974" in row["fixture"]
        and "modified derivative" in row["fixture"]
        for row in payload["results"]
    )
