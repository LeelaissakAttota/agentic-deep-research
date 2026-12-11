"""P7-04: production-guard, logical backup/restore and schema-fail-closed rules.

Two layers are supported:

* **Application-level logical backup** (``backup_sessions`` /
  ``restore_sessions``): reuses the existing versioned ``deep-research-migrate``
  JSONL contract and the fail-closed ``ResearchSessionSnapshot`` validation.
  This is the path exercised by the disposable-PostgreSQL verification.
* **Full-cluster physical backup** (``build_dump_command`` /
  ``build_restore_command``): builds safe argv for ``pg_dump``/``pg_restore``
  without a shell. Passwords are passed only through the process environment
  and never appear in a command list, result or log.

Nothing here connects to a database at import time; all execution is explicit
and bounded. No production database is ever targeted implicitly.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from deep_research.persistence.contracts import CURRENT_SCHEMA_VERSION, ResearchSessionRepository
from deep_research.scale.migrate import export_sessions, import_sessions

TASK_ID = "P7-04"

#: Loopback hosts are the only implicit-safe targets for a backup operation.
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class BackupTargetError(Exception):
    """A backup/restore target was rejected by the production guard."""


class RestoreSchemaMismatch(BackupTargetError):
    """A stored schema version is incompatible with this application version."""


class BackupPlan(BaseModel):
    """Validated, bounded backup target; credentials are held as ``SecretStr``."""

    model_config = ConfigDict(extra="forbid")

    database_url: SecretStr
    output_path: Path
    allow_nonlocal: bool = False
    expected_schema_version: int = Field(default=CURRENT_SCHEMA_VERSION, ge=1)
    timeout_seconds: int = Field(default=120, ge=1, le=900)
    command_prefix: tuple[str, ...] = ()

    @field_validator("output_path")
    @classmethod
    def _bounded_path(cls, value: Path) -> Path:
        if len(str(value)) > 500:
            raise ValueError("backup output path is too long")
        return value

    @model_validator(mode="after")
    def _production_guard(self) -> BackupPlan:
        parts = urlsplit(self.database_url.get_secret_value())
        if parts.scheme not in ("postgresql", "postgres"):
            raise BackupTargetError("backup target must be a PostgreSQL URL")
        host = (parts.hostname or "").lower()
        if host not in _LOOPBACK_HOSTS and not self.allow_nonlocal:
            raise BackupTargetError(
                "non-loopback backup target rejected; set allow_nonlocal only for an explicitly authorised production backup"
            )
        if not parts.path or parts.path == "/":
            raise BackupTargetError("backup target must name a database")
        return self

    def connection_parts(self) -> tuple[str, int, str, str]:
        """Return ``(host, port, user, database)``; the password is excluded."""
        parts = urlsplit(self.database_url.get_secret_value())
        port = parts.port or 5432
        return (parts.hostname or "localhost", port, unquote(parts.username or ""), parts.path.lstrip("/"))

    def password_env(self) -> dict[str, str]:
        """Return a process environment containing the password only."""
        parts = urlsplit(self.database_url.get_secret_value())
        password = unquote(parts.password or "")
        return {"PGPASSWORD": password} if password else {}

    def safe_target(self) -> str:
        """Credential-free label safe for reports and logs."""
        host, port, _user, database = self.connection_parts()
        return f"postgresql://{host}:{port}/{database}"


def verify_schema_version(stored_version: int, expected_version: int) -> None:
    """Fail closed when a backup's schema version cannot be restored safely."""
    if not isinstance(stored_version, int) or not isinstance(expected_version, int):
        raise RestoreSchemaMismatch("schema versions must be integers")
    if stored_version != expected_version:
        raise RestoreSchemaMismatch(f"backup schema version {stored_version} is incompatible with expected {expected_version}")


def build_dump_command(plan: BackupPlan) -> list[str]:
    """Build a shell-free ``pg_dump`` argv for a custom-format backup."""
    host, port, user, database = plan.connection_parts()
    args = [
        "pg_dump",
        "--format=custom",
        "--no-owner",
        "--no-privileges",
        "--host",
        host,
        "--port",
        str(port),
        "--dbname",
        database,
        "--file",
        plan.output_path.as_posix(),
    ]
    if user:
        args.extend(["--username", user])
    return [*plan.command_prefix, *args]


def build_restore_command(plan: BackupPlan, dump_path: Path) -> list[str]:
    """Build a shell-free ``pg_restore`` argv against an explicitly allowed target."""
    host, port, user, database = plan.connection_parts()
    args = [
        "pg_restore",
        "--clean",
        "--if-exists",
        "--no-owner",
        "--no-privileges",
        "--host",
        host,
        "--port",
        str(port),
        "--dbname",
        database,
        dump_path.as_posix(),
    ]
    if user:
        args.extend(["--username", user])
    return [*plan.command_prefix, *args]


def _execute(
    argv: Sequence[str],
    *,
    env: Mapping[str, str],
    timeout: int,
    runner: Callable[..., subprocess.CompletedProcess[str]],
) -> dict[str, Any]:
    completed = runner(list(argv), env=env, capture_output=True, text=True, timeout=timeout, check=False)
    return {"returncode": int(completed.returncode), "command": argv[0]}


def run_dump(
    plan: BackupPlan,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run a bounded dump; the result never contains the database URL or password."""
    process_env = dict(env or {})
    process_env.update(plan.password_env())
    return _execute(build_dump_command(plan), env=process_env, timeout=plan.timeout_seconds, runner=runner)


def run_restore(
    plan: BackupPlan,
    dump_path: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run a bounded restore against the explicitly allowed target."""
    process_env = dict(env or {})
    process_env.update(plan.password_env())
    return _execute(build_restore_command(plan, dump_path), env=process_env, timeout=plan.timeout_seconds, runner=runner)


def backup_sessions(repository: ResearchSessionRepository, out: Path) -> int:
    """Write a logical, versioned session backup; returns the session count."""
    return export_sessions(repository, out)


def restore_sessions(
    repository: ResearchSessionRepository,
    backup_path: Path,
    *,
    stored_schema_version: int = CURRENT_SCHEMA_VERSION,
    expected_schema_version: int = CURRENT_SCHEMA_VERSION,
) -> int:
    """Restore sessions, failing closed on an incompatible schema version."""
    verify_schema_version(stored_schema_version, expected_schema_version)
    return import_sessions(repository, backup_path)
