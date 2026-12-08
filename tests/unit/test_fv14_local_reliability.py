"""Unit tests for scripts/bench_local_reliability.py: metrics, schema and safety."""

from __future__ import annotations

import importlib.util
import json
import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "scripts" / "bench_local_reliability.py"
RESULT_PATH = ROOT / "docs" / "benchmarks" / "results" / "local_reliability.json"
TOP_LEVEL_KEYS = {"suite", "generated_at", "git_sha", "env", "results"}
REQUIRED_KEYS = {
    "capability",
    "metric",
    "value",
    "unit",
    "higher_is_better",
    "fixture",
    "status",
    "reason",
}


def _load_module() -> Any:
    spec = importlib.util.spec_from_file_location("bench_local_reliability_under_test", MODULE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


bench = _load_module()


def _test_db_url(*, host: str = "127.0.0.1", port: int = 5433) -> str:
    """Password-less loopback test URL; placeholders only, never a real credential."""
    return f"postgresql://u@{host}:{port}/adr_test"


def _assert_schema(payload: dict[str, Any]) -> None:
    assert set(payload) == TOP_LEVEL_KEYS
    assert payload["suite"] == "local_reliability"
    assert isinstance(datetime.fromisoformat(payload["generated_at"]), datetime)
    assert isinstance(payload["git_sha"], str) and payload["git_sha"]
    assert set(payload["env"]) == {"os", "python"}
    assert all(isinstance(payload["env"][key], str) and payload["env"][key] for key in ("os", "python"))
    assert isinstance(payload["results"], list) and payload["results"]
    for row in payload["results"]:
        assert set(row) == REQUIRED_KEYS
        assert isinstance(row["capability"], str) and row["capability"]
        assert isinstance(row["metric"], str) and row["metric"]
        assert isinstance(row["unit"], str) and row["unit"]
        assert isinstance(row["higher_is_better"], bool)
        assert isinstance(row["fixture"], str) and row["fixture"]
        assert row["status"] in {"measured", "skipped"}
        if row["status"] == "measured":
            assert isinstance(row["value"], (int, float)) and not isinstance(row["value"], bool)
            assert row["reason"] is None
        else:
            assert row["value"] is None
            assert isinstance(row["reason"], str) and row["reason"]


def test_percentile_on_hand_computed_case() -> None:
    values = [1.0, 2.0, 3.0, 4.0]
    assert bench.percentile(values, 0.5) == 2.5
    assert bench.percentile(values, 0.0) == 1.0
    assert bench.percentile(values, 1.0) == 4.0
    assert bench.percentile([7.0], 0.95) == 7.0
    assert bench.percentile([0.0, 10.0, 20.0, 30.0, 40.0], 0.95) == 38.0
    with pytest.raises(ValueError):
        bench.percentile([], 0.5)
    with pytest.raises(ValueError):
        bench.percentile(values, 1.5)


def test_summarize_on_hand_computed_case() -> None:
    summary = bench.summarize([10.0, 20.0, 30.0, 40.0], elapsed=2.0, unit="job")
    assert summary["p50_ms"] == 25.0
    assert summary["p95_ms"] == 38.5
    assert summary["throughput"] == 2.0
    assert summary["unit"] == "job"


def test_result_rows_have_exact_dashboard_keys() -> None:
    measured = bench.result("api", "p50_ms_health", 1.25, "ms", False, "fixture")
    skipped = bench.result("soak", "optional", None, "n/a", False, "fixture", "skipped by scope")
    assert set(measured) == REQUIRED_KEYS and measured["status"] == "measured" and measured["reason"] is None
    assert set(skipped) == REQUIRED_KEYS and skipped["status"] == "skipped" and skipped["value"] is None


def test_bench_url_uses_adr_test_and_does_not_mutate_env(monkeypatch: pytest.MonkeyPatch) -> None:
    original = "postgresql+psycopg://benchuser@127.0.0.1:5433/adr_test"
    monkeypatch.setenv("ADR_TEST_DATABASE_URL", original)
    url, reason = bench._bench_url()
    assert reason is None and url is not None
    assert url.endswith("/adr_test") and "adr_test_v2" not in url
    assert os.environ["ADR_TEST_DATABASE_URL"] == original


@pytest.mark.parametrize(
    ("raw", "fragment"),
    [
        (_test_db_url(port=5434), "5434"),
        (_test_db_url(host="db.example.invalid"), "loopback"),
    ],
)
def test_bench_url_refuses_reserved_port_and_remote_host(
    monkeypatch: pytest.MonkeyPatch, raw: str, fragment: str
) -> None:
    monkeypatch.setenv("ADR_TEST_DATABASE_URL", raw)
    url, reason = bench._bench_url()
    assert url is None and reason is not None and fragment in reason


def test_offline_env_is_restored_and_strips_live_provider_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_api_key = f"test-{uuid.uuid4().hex}"
    monkeypatch.setenv("DEEP_RESEARCH_OPENROUTER_API_KEY", fake_api_key)
    monkeypatch.setenv("ADR_REDIS_URL", "redis://127.0.0.1:6379/0")
    monkeypatch.setenv("ADR_TEST_DATABASE_URL", _test_db_url())
    with bench.offline_env():
        assert "DEEP_RESEARCH_OPENROUTER_API_KEY" not in os.environ
        assert "ADR_REDIS_URL" not in os.environ
        assert os.environ["DEEP_RESEARCH_DISABLE_DOTENV"] == "1"
    assert os.environ["DEEP_RESEARCH_OPENROUTER_API_KEY"] == fake_api_key
    assert os.environ["ADR_REDIS_URL"] == "redis://127.0.0.1:6379/0"
    assert os.environ["ADR_TEST_DATABASE_URL"].endswith("/adr_test")


def test_child_env_is_sanitized_and_targets_adr_test() -> None:
    test_url = "postgresql://u@127.0.0.1:5433/adr_test"
    env = bench._child_env(test_url)
    assert env["ADR_DATABASE_URL"].endswith("/adr_test")
    assert env["ADR_TEST_DATABASE_URL"].endswith("/adr_test")
    assert "ADR_REDIS_URL" not in env
    assert "DEEP_RESEARCH_OPENROUTER_API_KEY" not in env
    assert env["DEEP_RESEARCH_RESEARCH_MODE"] == "offline"
    assert env["DEEP_RESEARCH_AGENT_MODE"] == "deterministic"


def test_job_rows_measure_all_required_concurrency_levels() -> None:
    rows = bench._job_rows(10)
    by_metric = {row["metric"]: row for row in rows}
    for level in (1, 5, 10):
        for prefix in ("p50_ms_c", "p95_ms_c", "jobs_per_s_c", "errors_c"):
            assert f"{prefix}{level}" in by_metric
    assert all(by_metric[f"errors_c{level}"]["value"] == 0 for level in (1, 5, 10))
    assert all(by_metric[f"jobs_per_s_c{level}"]["value"] > 0 for level in (1, 5, 10))
    assert {row["capability"] for row in rows} == {"jobs"}


def test_termination_sql_is_scoped_to_own_tagged_backends() -> None:
    sql = bench.TERMINATE_SQL
    assert "application_name = :app" in sql
    assert "datname = :db" in sql
    assert "pid <> pg_backend_pid()" in sql
    assert "pg_terminate_backend" in sql
    assert bench.APP_NAME == "adr-fv14"
    assert bench.BENCH_DB_NAME == "adr_test"
    assert bench.FORBIDDEN_PORT == 5434


def test_pytest_lock_writes_owner_and_removes_only_own_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = tmp_path / "pytest"
    sibling = tmp_path / "other"
    sibling.mkdir()
    monkeypatch.setattr(bench, "LOCK_DIR", lock)
    with bench.pytest_lock(True) as held:
        assert held is True
        assert (lock / "owner.txt").read_text(encoding="utf-8").strip() == "FV-14"
    assert not lock.exists()
    assert sibling.exists()


def test_stop_api_only_touches_the_child_it_started() -> None:
    class FakeProcess:
        def __init__(self) -> None:
            self.killed = False
            self.waited = False

        def poll(self) -> None:
            return None

        def send_signal(self, _signal: int) -> None:
            raise ValueError("unsupported signal")

        def kill(self) -> None:
            self.killed = True

        def wait(self, timeout: float | None = None) -> int:
            self.waited = True
            return 0

    process = FakeProcess()
    bench._stop_api(process)  # type: ignore[arg-type]
    assert process.killed and process.waited


def test_measured_json_matches_dashboard_schema() -> None:
    payload = json.loads(RESULT_PATH.read_text(encoding="utf-8"))
    _assert_schema(payload)
    capabilities = {row["capability"] for row in payload["results"]}
    assert {"api", "jobs", "pool", "resources", "reliability", "soak"} <= capabilities
    assert any(row["status"] == "measured" for row in payload["results"])
    assert any(row["capability"] == "soak" and row["status"] == "skipped" for row in payload["results"])


def test_main_writes_valid_json_without_database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(bench, "_bench_url", lambda: (None, "no database for this test"))
    output = tmp_path / "local_reliability.json"
    assert bench.main(["--output", str(output), "--requests-per-level", "10"]) == 0
    payload = json.loads(output.read_text(encoding="utf-8"))
    _assert_schema(payload)
    assert all(row["status"] == "skipped" for row in payload["results"])
