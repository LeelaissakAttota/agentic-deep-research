"""P7-04 extension: opt-in WAL archiving and point-in-time recovery helper.

This module does **not** connect to PostgreSQL and does not run anything at
import time. It only builds shell-free argv for ``pg_basebackup``, renders the
PostgreSQL recovery settings, and (on explicit request) writes the two files
that start recovery in a prepared data directory.

Safety rules (fail closed):

* ``source_url`` must be PostgreSQL and loopback unless ``allow_nonlocal=True``.
* ``acknowledge_destructive=True`` is required for every restore/preparation
  helper; generating an ``archive_command`` string does not need it.
* Passwords live only in the child process environment (``PGPASSWORD``); they
  never appear in argv, generated configuration, results, reports or logs.
* Paths must be absolute, bounded and free of shell metacharacters because they
  are embedded in PostgreSQL's shell-evaluated ``archive_command`` /
  ``restore_command``. Recovery times must be timezone-aware ISO-8601.
* No live PITR has been validated. See ``docs/DATABASE_BACKUP_RECOVERY.md``.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Mapping
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from deep_research.persistence.backup import _LOOPBACK_HOSTS

TASK_ID = "P7-04/PITR"
_UNSAFE_PATH_CHARS = frozenset("'\"`$;&|<>()!*\n\r\t\x00\\")


class PitrTargetError(Exception):
    """A PITR target or parameter was rejected by a fail-closed guard."""


class PitrNotAcknowledged(PitrTargetError):
    """A destructive/restore helper was used without explicit acknowledgement."""


def _safe_path(value: Path) -> Path:
    """Absolute, bounded, shell-safe POSIX-renderable path."""
    text = value.as_posix()
    # Accept POSIX-rooted paths on Windows hosts too: they are rendered with
    # as_posix() for pg_basebackup/pg_restore inside a Linux container.
    rooted = value.is_absolute() or text.startswith("/")
    if not rooted or len(text) > 500 or any(ch in text for ch in _UNSAFE_PATH_CHARS):
        raise ValueError("PITR paths must be absolute, bounded and free of shell metacharacters")
    return value


def parse_recovery_time(value: str | None) -> str:
    """Canonical, timezone-aware ISO-8601 recovery timestamp (fail closed)."""
    if not isinstance(value, str) or not value.strip():
        raise PitrTargetError("recovery_target_time must be a timezone-aware ISO-8601 timestamp")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise PitrTargetError("recovery_target_time is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None:
        raise PitrTargetError("recovery_target_time must include a UTC offset (e.g. 2026-11-22T10:30:00Z)")
    return parsed.isoformat()


class PitrPlan(BaseModel):
    """Validated, bounded PITR target; credentials are held as ``SecretStr``."""

    model_config = ConfigDict(extra="forbid")

    source_url: SecretStr
    archive_dir: Path
    data_dir: Path
    recovery_target_time: str | None = None
    command_prefix: tuple[str, ...] = ()
    allow_nonlocal: bool = False
    acknowledge_destructive: bool = False
    timeout_seconds: int = Field(default=300, ge=1, le=3600)

    @field_validator("archive_dir", "data_dir")
    @classmethod
    def _bounded_path(cls, value: Path) -> Path:
        return _safe_path(value)

    @model_validator(mode="after")
    def _guards(self) -> PitrPlan:
        parts = urlsplit(self.source_url.get_secret_value())
        if parts.scheme not in ("postgresql", "postgres"):
            raise PitrTargetError("PITR source must be a PostgreSQL URL")
        host = (parts.hostname or "").lower()
        if host not in _LOOPBACK_HOSTS and not self.allow_nonlocal:
            raise PitrTargetError(
                "non-loopback PITR target rejected; set allow_nonlocal only for an explicitly authorised production operation"
            )
        if not parts.path or parts.path == "/":
            raise PitrTargetError("PITR source must name a database")
        if self.archive_dir.as_posix() == self.data_dir.as_posix():
            raise PitrTargetError("WAL archive and recovery data directory must differ")
        if self.recovery_target_time is not None:
            parse_recovery_time(self.recovery_target_time)
        return self

    def connection_parts(self) -> tuple[str, int, str, str]:
        """``(host, port, user, database)``; never includes the password."""
        parts = urlsplit(self.source_url.get_secret_value())
        return (parts.hostname or "localhost", parts.port or 5432, unquote(parts.username or ""), parts.path.lstrip("/"))

    def password_env(self) -> dict[str, str]:
        """Process environment containing the password only."""
        parts = urlsplit(self.source_url.get_secret_value())
        password = unquote(parts.password or "")
        return {"PGPASSWORD": password} if password else {}

    def safe_target(self) -> str:
        """Credential-free label safe for reports and logs."""
        host, port, _user, database = self.connection_parts()
        return f"postgresql://{host}:{port}/{database}"


def _require_acknowledgement(plan: PitrPlan) -> None:
    if not plan.acknowledge_destructive:
        raise PitrNotAcknowledged("PITR restore helpers require acknowledge_destructive=True on the plan")


def wal_archive_command(plan: PitrPlan) -> str:
    """PostgreSQL ``archive_command`` for WAL files; no credentials or shell injection."""
    archive = plan.archive_dir.as_posix()
    return f"test ! -f '{archive}/%f' && cp '%p' '{archive}/%f'"


def build_basebackup_command(plan: PitrPlan) -> list[str]:
    """Shell-free ``pg_basebackup`` argv (plain format, streamed WAL, no password prompt)."""
    _require_acknowledgement(plan)
    host, port, user, database = plan.connection_parts()
    args = [
        "pg_basebackup",
        "--host",
        host,
        "--port",
        str(port),
        "--dbname",
        database,
        "--pgdata",
        plan.data_dir.as_posix(),
        "--format=plain",
        "--wal-method=stream",
        "--checkpoint=fast",
        "--progress",
        "--no-password",
    ]
    if user:
        args.extend(["--username", user])
    return [*plan.command_prefix, *args]


def recovery_settings(plan: PitrPlan) -> dict[str, str]:
    """Ordered recovery settings for ``postgresql.auto.conf`` (no credentials)."""
    _require_acknowledgement(plan)
    if plan.recovery_target_time is None:
        raise PitrTargetError("recovery_target_time is required for a point-in-time restore")
    archive = plan.archive_dir.as_posix()
    return {
        "restore_command": f"cp '{archive}/%f' '%p'",
        "recovery_target_time": parse_recovery_time(plan.recovery_target_time),
        "recovery_target_action": "promote",
        "recovery_target_timeline": "latest",
    }


def _quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def render_recovery_config(plan: PitrPlan) -> str:
    """Render recovery settings as PostgreSQL ``key = 'value'`` lines."""
    lines = [f"{key} = {_quote(value)}" for key, value in recovery_settings(plan).items()]
    return "\n".join(lines) + "\n"


def write_recovery_files(
    plan: PitrPlan,
    *,
    base_dir: Path | None = None,
    overwrite: bool = False,
) -> tuple[Path, Path]:
    """Write ``postgresql.auto.conf`` and ``recovery.signal`` into a prepared data dir.

    The caller must have already restored a base backup into ``base_dir`` and
    stopped the server. Existing recovery files are never overwritten unless
    ``overwrite=True`` is passed explicitly.
    """
    _require_acknowledgement(plan)
    target = _safe_path(base_dir or plan.data_dir)
    if not target.is_dir():
        raise PitrTargetError("recovery data directory does not exist")
    config, signal = target / "postgresql.auto.conf", target / "recovery.signal"
    if not overwrite and (config.exists() or signal.exists()):
        raise PitrTargetError("recovery files already exist; pass overwrite=True deliberately")
    config.write_text(render_recovery_config(plan), encoding="utf-8")
    signal.write_text("", encoding="utf-8")
    return config, signal


def run_basebackup(
    plan: PitrPlan,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run a bounded base backup; the result contains no URL, path or password."""
    _require_acknowledgement(plan)
    process_env = dict(env or {})
    process_env.update(plan.password_env())
    argv = build_basebackup_command(plan)
    completed = runner(argv, env=process_env, capture_output=True, text=True, timeout=plan.timeout_seconds, check=False)
    return {"returncode": int(completed.returncode), "command": argv[0]}


def run_pitr_sequence(
    plan: PitrPlan,
    *,
    base_dir: Path | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build a bounded base backup, then write recovery files (server stays stopped).

    Starting PostgreSQL to complete recovery is deliberately left to the
    operator: it is instance-specific and this helper never claims to validate
    a live PITR.
    """
    result = run_basebackup(plan, runner=runner, env=env)
    config, signal = write_recovery_files(plan, base_dir=base_dir)
    result["recovery_config"] = config.name
    result["recovery_signal"] = signal.name
    return result


__all__ = [
    "PitrNotAcknowledged",
    "PitrPlan",
    "PitrTargetError",
    "TASK_ID",
    "build_basebackup_command",
    "parse_recovery_time",
    "render_recovery_config",
    "recovery_settings",
    "run_basebackup",
    "run_pitr_sequence",
    "wal_archive_command",
    "write_recovery_files",
]
