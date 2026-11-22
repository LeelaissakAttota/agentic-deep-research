"""P7-04: backup plan guards, fail-closed restore and logical round-trip."""

from __future__ import annotations

import subprocess
from pathlib import Path
from uuid import UUID

import pytest

from deep_research.domain.research.research_state import ResearchState
from deep_research.domain.research_request import ResearchRequest
from deep_research.persistence.backup import (
    BackupPlan,
    BackupTargetError,
    RestoreSchemaMismatch,
    backup_sessions,
    build_dump_command,
    build_restore_command,
    restore_sessions,
    run_dump,
    verify_schema_version,
)
from deep_research.persistence.contracts import ResearchSessionSnapshot


class _Repo:
    def __init__(self) -> None:
        self.items: dict[UUID, ResearchSessionSnapshot] = {}

    def initialize(self) -> None:
        return None

    def save_session(self, snapshot: ResearchSessionSnapshot) -> None:
        self.items[snapshot.request.id] = snapshot

    def load_session(self, session_id: UUID) -> ResearchSessionSnapshot:
        return self.items[session_id]

    def list_sessions(self, limit: int = 100) -> list[ResearchSessionSnapshot]:
        return list(self.items.values())[:limit]

    def delete_session(self, session_id: UUID) -> bool:
        return self.items.pop(session_id, None) is not None


def _plan(**overrides: object) -> BackupPlan:
    values: dict[str, object] = {
        "database_url": "postgresql://adr:fake-local-pass@127.0.0.1:15433/adr_test",
        "output_path": Path("data/backups/sessions.jsonl"),
    }
    values.update(overrides)
    return BackupPlan.model_validate(values)


def test_production_guard_rejects_nonloopback_targets_by_default() -> None:
    with pytest.raises(BackupTargetError):
        _plan(database_url="postgresql://user:pw@db.internal.example:5432/prod")
    assert _plan(database_url="postgresql://user:pw@db.internal.example:5432/prod",
                 allow_nonlocal=True).allow_nonlocal is True
    with pytest.raises(BackupTargetError):
        _plan(database_url="sqlite:///local.db")


def test_commands_and_results_never_carry_credentials() -> None:
    plan = _plan(command_prefix=("docker", "exec", "adr-pg"))
    dump = build_dump_command(plan)
    restore = build_restore_command(plan, Path("sessions.dump"))
    assert dump[:3] == ["docker", "exec", "adr-pg"]
    assert dump[3] == "pg_dump" and "pg_dump" not in "".join(plan.safe_target())
    assert "fake-local-pass" not in "".join(dump)
    assert "fake-local-pass" not in "".join(restore)
    assert "fake-local-pass" not in plan.safe_target()
    assert plan.password_env() == {"PGPASSWORD": "fake-local-pass"}


def test_commands_use_posix_paths_for_container_exec() -> None:
    plan = _plan(output_path=Path("/tmp/adr_phase3.dump"),
                 command_prefix=("docker", "exec", "adr-pg"))
    dump = build_dump_command(plan)
    restore = build_restore_command(plan, Path("/tmp/adr_phase3.dump"))
    assert "/tmp/adr_phase3.dump" in dump
    assert "/tmp/adr_phase3.dump" in restore
    assert "\\tmp\\adr_phase3.dump" not in "".join(dump)
    assert "\\tmp\\adr_phase3.dump" not in "".join(restore)


def test_dump_execution_is_bounded_and_sanitized() -> None:
    seen: dict[str, object] = {}

    def runner(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    result = run_dump(_plan(), runner=runner)  # type: ignore[arg-type]
    assert result == {"returncode": 0, "command": "pg_dump"}
    assert seen["timeout"] == 120
    assert (seen["env"] or {})["PGPASSWORD"] == "fake-local-pass"


def test_schema_mismatch_fails_closed() -> None:
    verify_schema_version(1, 1)
    with pytest.raises(RestoreSchemaMismatch):
        verify_schema_version(2, 1)
    with pytest.raises(RestoreSchemaMismatch):
        restore_sessions(_Repo(), Path("none.jsonl"), stored_schema_version=99)


def test_logical_backup_restore_round_trip(tmp_path: Path) -> None:
    request = ResearchRequest(objective="disposable round-trip")
    snapshot = ResearchSessionSnapshot(
        request=request,
        state=ResearchState(request_id=request.id),
        report_metadata={"marker": "before"},
    )
    source = _Repo()
    source.save_session(snapshot)
    backup = tmp_path / "sessions.jsonl"
    assert backup_sessions(source, backup) == 1

    target = _Repo()  # simulates a fresh disposable database
    assert restore_sessions(target, backup) == 1
    restored = target.load_session(request.id)
    assert restored.report_metadata == {"marker": "before"}
    assert restored.request.objective == "disposable round-trip"
    assert restored.state.messages == []
