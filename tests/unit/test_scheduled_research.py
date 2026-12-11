"""Unit tests for scripts/scheduled_research.py (mocks only; no network, DB or paid calls)."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "scheduled_research.py"
_SPEC = importlib.util.spec_from_file_location("scheduled_research_under_test", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
scheduled_research = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = scheduled_research
_SPEC.loader.exec_module(scheduled_research)


@pytest.fixture(autouse=True)
def _never_call_real_runner(monkeypatch: pytest.MonkeyPatch) -> None:
    """Guard: no test may call run_once or start a real event loop."""

    def forbidden(_job: Any) -> None:
        raise AssertionError("real runner must not be called in unit tests")

    monkeypatch.setattr(scheduled_research, "run_research_job", forbidden)


class Recorder:
    """Mock runner: records job names and optionally raises for one job."""

    def __init__(self, fail_on: str | None = None) -> None:
        self.calls: list[str] = []
        self.fail_on = fail_on

    def __call__(self, job: Any) -> None:
        self.calls.append(job.name)
        if job.name == self.fail_on:
            raise ValueError("boom")


def write_jobs(path: Path, jobs: Any) -> Path:
    path.write_text(json.dumps(jobs), encoding="utf-8")
    return path


def sample_jobs() -> list[dict[str, Any]]:
    return [
        {"name": "alpha", "query": "What is coral bleaching?", "enabled": True},
        {"name": "beta", "query": "Summarise tidal cooling", "enabled": True, "tenant_id": "tenant-1"},
        {"name": "gamma", "query": "Disabled question", "enabled": False},
    ]


def test_dry_run_prints_plan_and_makes_no_runner_calls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())

    def forbidden(_job: Any) -> None:
        raise AssertionError("dry-run must not call the runner")

    monkeypatch.setattr(scheduled_research, "run_research_job", forbidden)
    assert scheduled_research.main([str(jobs_path)]) == 0
    out, err = capsys.readouterr()
    assert '"name": "alpha"' in out
    assert "What is coral bleaching?" in out
    assert '"name": "beta"' in out
    assert "Summarise tidal cooling" in out
    assert "gamma" not in out
    assert "tenant-1" not in out + err
    assert "error" not in err.lower()


@pytest.mark.parametrize(
    "bad_jobs",
    [
        {"jobs": [{"name": "a", "query": "q", "enabled": True, "surprise": 1}]},
        {"jobs": [{"name": "a", "surprise": 1, "enabled": True}], "other": []},
        {"jobs": [{"name": "a", "query": "q"}]},
        {"jobs": [{"name": "a", "query": "", "enabled": True}]},
        {"jobs": [{"name": "a", "query": "q", "enabled": "yes"}]},
        {"jobs": [{"name": "a", "query": "q", "enabled": True, "tenant_id": ""}]},
        {"jobs": "not-a-list"},
        [{"name": "a", "query": "q", "enabled": True, "extra": None}],
        [42],
    ],
)
def test_invalid_jobs_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str], bad_jobs: Any) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", bad_jobs)
    assert scheduled_research.main([str(jobs_path), "--execute"]) == 2
    out, err = capsys.readouterr()
    assert "jobs file error" in err
    assert out == ""


def test_malformed_json_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jobs_path = tmp_path / "jobs.json"
    jobs_path.write_text("{not json", encoding="utf-8")
    assert scheduled_research.main([str(jobs_path)]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_one_failing_job_does_not_stop_others(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    recorder = Recorder(fail_on="beta")
    monkeypatch.setattr(scheduled_research, "run_research_job", recorder)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(tmp_path / "state"),
            ]
        )
        == 1
    )
    assert recorder.calls == ["alpha", "beta"]
    out, err = capsys.readouterr()
    assert '"event": "job_failed"' in out
    assert '"job": "beta"' in out
    assert '"event": "job_succeeded"' in out
    assert '"job": "alpha"' in out
    assert '"failed": 1' in out


def test_disabled_jobs_skipped(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    recorder = Recorder()
    monkeypatch.setattr(scheduled_research, "run_research_job", recorder)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(tmp_path / "state"),
            ]
        )
        == 0
    )
    assert recorder.calls == ["alpha", "beta"]
    assert '"reason": "disabled"' in capsys.readouterr().out


def test_lock_prevents_concurrent_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    state_dir = tmp_path / "state"
    lock_path = scheduled_research.lock_path_for(jobs_path, state_dir)
    state_dir.mkdir()
    scheduled_research._write_lock(lock_path)
    recorder = Recorder()
    monkeypatch.setattr(scheduled_research, "run_research_job", recorder)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(state_dir),
            ]
        )
        == 1
    )
    assert recorder.calls == []
    assert lock_path.is_file()


def test_stale_lock_is_reclaimed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    lock_path = scheduled_research.lock_path_for(jobs_path, state_dir)
    old = (datetime.now(timezone.utc) - timedelta(seconds=7200)).isoformat()
    lock_path.write_text(json.dumps({"pid": 999999, "created_at": old}), encoding="utf-8")
    recorder = Recorder()
    monkeypatch.setattr(scheduled_research, "run_research_job", recorder)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(state_dir),
                "--lock-timeout",
                "60",
            ]
        )
        == 0
    )
    assert recorder.calls == ["alpha", "beta"]
    assert not lock_path.exists()


def test_lock_released_after_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    state_dir = tmp_path / "state"
    lock_path = scheduled_research.lock_path_for(jobs_path, state_dir)
    recorder = Recorder()
    monkeypatch.setattr(scheduled_research, "run_research_job", recorder)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(state_dir),
            ]
        )
        == 0
    )
    assert not lock_path.exists()


def test_no_secret_env_value_in_output(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    api_secret = "sk-or-super-secret-abcdefgh1234"
    db_secret = "postgresql://user:hunter2@localhost:5432/private_db"
    monkeypatch.setenv("SCHED_TEST_API_KEY", api_secret)
    monkeypatch.setenv("SCHED_TEST_DATABASE_URL", db_secret)
    monkeypatch.setattr(scheduled_research, "run_research_job", Recorder(fail_on="beta"))
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(tmp_path / "state"),
            ]
        )
        == 1
    )
    out, err = capsys.readouterr()
    assert api_secret not in out + err
    assert db_secret not in out + err
    assert "hunter2" not in out + err


def test_all_jobs_succeed_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    monkeypatch.setattr(scheduled_research, "run_research_job", Recorder())
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(tmp_path / "state"),
            ]
        )
        == 0
    )
    assert '"failed": 0' in capsys.readouterr().out


def test_bad_lock_timeout_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    assert scheduled_research.main([str(jobs_path), "--lock-timeout", "0"]) == 2
    assert "lock-timeout" in capsys.readouterr().err


def test_logging_does_not_cache_a_captured_stream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: a closed capsys stream must not poison logs in later tests."""
    jobs_path = write_jobs(tmp_path / "jobs.json", sample_jobs())
    monkeypatch.setattr(scheduled_research, "run_research_job", Recorder())
    captured = io.StringIO()
    monkeypatch.setattr(sys, "stdout", captured)
    assert (
        scheduled_research.main(
            [
                str(jobs_path),
                "--execute",
                "--state-dir",
                str(tmp_path / "state"),
            ]
        )
        == 0
    )
    assert '"event": "run_summary"' in captured.getvalue()
    captured.close()
    replacement = io.StringIO()
    monkeypatch.setattr(sys, "stdout", replacement)
    scheduled_research.logger.info("after_capture", job="next")
    assert '"event": "after_capture"' in replacement.getvalue()
