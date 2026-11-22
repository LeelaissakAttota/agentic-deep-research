"""P7-04/PITR: opt-in WAL archiving + recovery helpers. Mocks only, no real DB."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from deep_research.persistence.pitr import (
    PitrNotAcknowledged,
    PitrPlan,
    PitrTargetError,
    build_basebackup_command,
    parse_recovery_time,
    render_recovery_config,
    recovery_settings,
    run_basebackup,
    run_pitr_sequence,
    wal_archive_command,
    write_recovery_files,
)

PASSWORD = "fake-local-pass"
URL = f"postgresql://adr:{PASSWORD}@127.0.0.1:15433/adr_test"


def _plan(**overrides: object) -> PitrPlan:
    values: dict[str, object] = {
        "source_url": URL,
        "archive_dir": Path("/var/lib/adr/wal-archive"),
        "data_dir": Path("/var/lib/adr/pgdata"),
        "recovery_target_time": "2026-11-22T10:30:00Z",
    }
    values.update(overrides)
    return PitrPlan.model_validate(values)


def test_plan_guards_reject_unsafe_targets_and_paths() -> None:
    with pytest.raises(PitrTargetError):
        _plan(source_url="postgresql://u:p@db.internal.example:5432/prod")
    assert _plan(source_url="postgresql://u:p@db.internal.example:5432/prod",
                 allow_nonlocal=True).allow_nonlocal is True
    with pytest.raises(PitrTargetError):
        _plan(source_url="sqlite:///local.db")
    with pytest.raises(PitrTargetError):
        _plan(source_url="postgresql://u:p@127.0.0.1:15433/")
    with pytest.raises(PitrTargetError):
        _plan(data_dir=Path("/var/lib/adr/wal-archive"))  # same as archive
    with pytest.raises(PitrTargetError):
        _plan(recovery_target_time="2026-11-22 10:30:00")  # no timezone
    with pytest.raises(ValidationError):
        _plan(archive_dir=Path("relative/wal"))
    with pytest.raises(ValidationError):
        _plan(data_dir=Path("/var/lib/adr/$(touch pwned)"))


def test_parse_recovery_time_accepts_offsets_and_rejects_garbage() -> None:
    assert parse_recovery_time("2026-11-22T10:30:00Z") == "2026-11-22T10:30:00+00:00"
    assert parse_recovery_time("2026-11-22T10:30:00+02:00").endswith("+02:00")
    for bad in ("not-a-time", "", "2026-11-22", None, "2026-11-22T10:30:00"):
        with pytest.raises(PitrTargetError):
            parse_recovery_time(bad)


def test_restore_helpers_require_explicit_acknowledgement() -> None:
    plan = _plan()
    assert "/var/lib/adr/wal-archive/%f" in wal_archive_command(_plan(recovery_target_time=None))  # config only
    with pytest.raises(PitrNotAcknowledged):
        build_basebackup_command(plan)
    with pytest.raises(PitrNotAcknowledged):
        recovery_settings(plan)
    with pytest.raises(PitrNotAcknowledged):
        write_recovery_files(plan, base_dir=Path("/nonexistent"))
    with pytest.raises(PitrNotAcknowledged):
        run_basebackup(plan, runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 0))


def test_basebackup_argv_is_credential_free_and_posix() -> None:
    plan = _plan(acknowledge_destructive=True, command_prefix=("docker", "exec", "adr-pg"))
    argv = build_basebackup_command(plan)
    assert argv[:3] == ["docker", "exec", "adr-pg"]
    assert argv[3] == "pg_basebackup"
    assert argv[argv.index("--host") + 1] == "127.0.0.1"
    assert argv[argv.index("--port") + 1] == "15433"
    assert argv[argv.index("--dbname") + 1] == "adr_test"
    assert argv[argv.index("--pgdata") + 1] == "/var/lib/adr/pgdata"
    assert argv[argv.index("--username") + 1] == "adr"
    assert "--no-password" in argv and "--wal-method=stream" in argv
    assert PASSWORD not in " ".join(argv)
    assert "adr:fake" not in plan.safe_target()
    assert plan.password_env() == {"PGPASSWORD": PASSWORD}


def test_wal_archive_command_is_shell_safe_and_credential_free() -> None:
    plan = _plan()
    command = wal_archive_command(plan)
    assert "archive_command" not in command  # it IS the command value
    assert command == "test ! -f '/var/lib/adr/wal-archive/%f' && cp '%p' '/var/lib/adr/wal-archive/%f'"
    assert PASSWORD not in command and "$(" not in command and ";" not in command


def test_recovery_settings_and_render_are_bounded() -> None:
    plan = _plan(acknowledge_destructive=True)
    settings = recovery_settings(plan)
    assert settings["recovery_target_time"] == "2026-11-22T10:30:00+00:00"
    assert settings["restore_command"] == "cp '/var/lib/adr/wal-archive/%f' '%p'"
    assert settings["recovery_target_action"] == "promote"
    assert settings["recovery_target_timeline"] == "latest"
    text = render_recovery_config(plan)
    assert "recovery_target_time = '2026-11-22T10:30:00+00:00'" in text
    assert PASSWORD not in text
    with pytest.raises(PitrTargetError):
        recovery_settings(_plan(acknowledge_destructive=True, recovery_target_time=None))


def test_write_recovery_files_fails_closed_and_refuses_overwrite(tmp_path: Path) -> None:
    plan = _plan(acknowledge_destructive=True)
    with pytest.raises(PitrTargetError):
        write_recovery_files(plan, base_dir=tmp_path / "missing")
    config, signal = write_recovery_files(plan, base_dir=tmp_path)
    assert config.name == "postgresql.auto.conf" and signal.name == "recovery.signal"
    assert signal.read_text(encoding="utf-8") == ""
    assert "restore_command" in config.read_text(encoding="utf-8")
    assert PASSWORD not in config.read_text(encoding="utf-8")
    with pytest.raises(PitrTargetError):
        write_recovery_files(plan, base_dir=tmp_path)
    write_recovery_files(plan, base_dir=tmp_path, overwrite=True)  # explicit override


def test_run_basebackup_is_bounded_and_sanitized() -> None:
    seen: dict[str, Any] = {}

    def runner(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.update({"argv": argv, **kwargs})
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    result = run_basebackup(_plan(acknowledge_destructive=True), runner=runner)  # type: ignore[arg-type]
    assert result == {"returncode": 0, "command": "pg_basebackup"}
    assert seen["timeout"] == 300
    assert (seen["env"] or {})["PGPASSWORD"] == PASSWORD
    assert PASSWORD not in repr(result)


def test_run_pitr_sequence_uses_mocked_runner_and_prepared_dir(tmp_path: Path) -> None:
    seen: list[list[str]] = []

    def runner(argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    plan = _plan(acknowledge_destructive=True)
    result = run_pitr_sequence(plan, base_dir=tmp_path, runner=runner)  # type: ignore[arg-type]
    assert result == {"returncode": 0, "command": "pg_basebackup",
                      "recovery_config": "postgresql.auto.conf", "recovery_signal": "recovery.signal"}
    assert len(seen) == 1 and seen[0][0] == "pg_basebackup"
    assert (tmp_path / "recovery.signal").is_file()
    assert PASSWORD not in repr(result)
