"""Scheduled research: validation, next-run maths and the ``research_schedules`` store.

The table comes ONLY from Alembic revision ``0009_research_schedules`` (D6: the
runtime never runs DDL). It is tenant-owned with strict RLS, so every read and
write runs inside :func:`deep_research.tenancy.db.tenant_transaction` with the
caller's tenant. The scheduler worker never bypasses RLS: it claims due rows
tenant by tenant (``ADR_SCHEDULER_TENANTS``, default ``legacy``) with
``SELECT ... FOR UPDATE SKIP LOCKED`` and advances ``next_run_at`` in the same
transaction, so two workers can never claim the same slot.

Times: ``minute``/``hour``/``weekday`` (Mon=0) are wall-clock values in the
schedule's ``timezone`` (default ``Asia/Kolkata``); every stored timestamp is
UTC-aware.
"""

from __future__ import annotations

import builtins
import os
import re
import threading
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import sqlalchemy as sa

TABLE = "research_schedules"
FREQUENCIES = ("hourly", "daily", "weekly")
DEFAULT_TIMEZONE = "Asia/Kolkata"
NAME_MAX = 120
QUERY_MAX = 4000
WEEKDAY_NAMES = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
SPEC_FIELDS = ("name", "query", "frequency", "minute", "hour", "weekday", "timezone", "enabled")
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_COLUMNS = (
    "id",
    "tenant_id",
    *SPEC_FIELDS,
    "next_run_at",
    "last_run_at",
    "last_run_id",
    "last_status",
    "created_at",
    "updated_at",
)


class ScheduleStoreUnavailable(RuntimeError):
    """The schedules table or database URL is not available (message never holds the URL)."""


class DuplicateScheduleName(ValueError):
    """A schedule with this name already exists for the tenant."""


@dataclass(frozen=True)
class ScheduleSpec:
    """What the user chooses: name, query and cadence (wall clock in ``timezone``)."""

    name: str
    query: str
    frequency: str
    minute: int
    hour: int | None = None
    weekday: int | None = None
    timezone: str = DEFAULT_TIMEZONE
    enabled: bool = True


@dataclass(frozen=True)
class Schedule:
    """One stored row (all columns)."""

    id: str
    tenant_id: str
    name: str
    query: str
    frequency: str
    minute: int
    hour: int | None
    weekday: int | None
    timezone: str
    enabled: bool
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None
    last_run_id: str | None = None
    last_status: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def spec(self) -> ScheduleSpec:
        return ScheduleSpec(**{name: getattr(self, name) for name in SPEC_FIELDS})

    def to_dict(self) -> dict[str, Any]:
        """JSON shape of the control API (tenant id is not echoed)."""
        data = asdict(self)
        data.pop("tenant_id", None)
        for key, value in list(data.items()):
            if isinstance(value, datetime):
                data[key] = _iso(value)
        return data


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _int_field(value: Any, label: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be a whole number between {low} and {high}")
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high}")
    return value


def _text_field(value: Any, label: str, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text")
    text = value.strip()
    if not text:
        raise ValueError(f"{label} must not be empty")
    if "\x00" in text:
        raise ValueError(f"{label} must not contain null characters")
    if len(text) > limit:
        raise ValueError(f"{label} must be at most {limit} characters")
    return text


def zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown time zone: {name[:64]}") from None


def validate_spec(spec: ScheduleSpec) -> ScheduleSpec:
    """Return a normalised copy or raise ``ValueError`` with a clear message."""
    name = _text_field(spec.name, "name", NAME_MAX)
    query = _text_field(spec.query, "query", QUERY_MAX)
    if spec.frequency not in FREQUENCIES:
        raise ValueError("frequency must be one of: hourly, daily, weekly")
    minute = _int_field(spec.minute, "minute", 0, 59)
    hour: int | None = None
    weekday: int | None = None
    if spec.frequency in ("daily", "weekly"):
        if spec.hour is None:
            raise ValueError(f"hour is required for a {spec.frequency} schedule")
        hour = _int_field(spec.hour, "hour", 0, 23)
    if spec.frequency == "weekly":
        if spec.weekday is None:
            raise ValueError("weekday is required for a weekly schedule (Mon=0 ... Sun=6)")
        weekday = _int_field(spec.weekday, "weekday", 0, 6)
    tz_name = _text_field(spec.timezone or DEFAULT_TIMEZONE, "timezone", 64)
    zone(tz_name)
    if not isinstance(spec.enabled, bool):
        raise ValueError("enabled must be true or false")
    return ScheduleSpec(name, query, spec.frequency, minute, hour, weekday, tz_name, spec.enabled)


def compute_next_run(spec: ScheduleSpec, after: datetime) -> datetime:
    """First slot strictly after ``after`` (aware), returned as an aware UTC datetime. Pure."""
    if after.tzinfo is None or after.utcoffset() is None:
        raise ValueError("after must be timezone-aware")
    spec = validate_spec(spec)
    tz = zone(spec.timezone)
    local = after.astimezone(tz)
    if spec.frequency == "hourly":
        candidate = local.replace(minute=spec.minute, second=0, microsecond=0)
        step = timedelta(hours=1)
    else:
        assert spec.hour is not None
        candidate = local.replace(hour=spec.hour, minute=spec.minute, second=0, microsecond=0)
        if spec.frequency == "weekly":
            assert spec.weekday is not None
            candidate += timedelta(days=(spec.weekday - local.weekday()) % 7)
            step = timedelta(days=7)
        else:
            step = timedelta(days=1)
    while candidate <= local:
        candidate += step
    # Wall-clock arithmetic: re-attach the zone so a DST change lands on the right offset.
    resolved = candidate.replace(tzinfo=None).replace(tzinfo=tz)
    return resolved.astimezone(timezone.utc)


def describe(spec: ScheduleSpec | Schedule) -> str:
    """Short human label, e.g. 'Daily at 08:00 IST' or 'Weekly Mon 09:30 IST'."""
    label = "IST" if spec.timezone == DEFAULT_TIMEZONE else spec.timezone
    if spec.frequency == "hourly":
        return f"Hourly at :{spec.minute:02d}"
    at = f"{(spec.hour or 0):02d}:{spec.minute:02d} {label}"
    if spec.frequency == "weekly" and spec.weekday is not None:
        return f"Weekly {WEEKDAY_NAMES[spec.weekday]} {at}"
    return f"Daily at {at}"


def spec_from_mapping(data: dict[str, Any]) -> ScheduleSpec:
    unknown = sorted(set(data) - set(SPEC_FIELDS))
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    missing = [k for k in ("name", "query", "frequency", "minute") if k not in data]
    if missing:
        raise ValueError(f"missing field(s): {', '.join(missing)}")
    return validate_spec(ScheduleSpec(**data))


def valid_id(schedule_id: str) -> bool:
    return bool(_UUID.match(str(schedule_id or "")))


def scheduler_tenants() -> tuple[str, ...]:
    """Tenants the worker serves: ``ADR_SCHEDULER_TENANTS`` (comma separated), default ``legacy``."""
    from deep_research.persistence.pg_store import LEGACY_TENANT_ID

    raw = os.environ.get("ADR_SCHEDULER_TENANTS", "")
    tenants = tuple(dict.fromkeys(t.strip() for t in raw.split(",") if t.strip()))
    return tenants or (LEGACY_TENANT_ID,)


class ScheduleStoreProtocol(Protocol):
    def list(self, tenant_id: str) -> builtins.list[Schedule]: ...
    def get(self, tenant_id: str, schedule_id: str) -> Schedule | None: ...
    def create(self, tenant_id: str, spec: ScheduleSpec, *, now: datetime | None = None) -> Schedule: ...
    def update(self, tenant_id: str, schedule_id: str, *, now: datetime | None = None, **fields: Any) -> Schedule | None: ...
    def delete(self, tenant_id: str, schedule_id: str) -> bool: ...
    def claim_due(self, now: datetime, limit: int = 10, tenant_ids: tuple[str, ...] | None = None) -> builtins.list[Schedule]: ...
    def record_result(self, tenant_id: str, schedule_id: str, run_id: str | None, status: str, at: datetime) -> None: ...


def _merged(current: Schedule, fields: dict[str, Any]) -> ScheduleSpec:
    unknown = sorted(set(fields) - set(SPEC_FIELDS))
    if unknown:
        raise ValueError(f"unknown field(s): {', '.join(unknown)}")
    values = {name: getattr(current, name) for name in SPEC_FIELDS}
    values.update(fields)
    if values["frequency"] == "hourly":
        values["hour"] = None
    if values["frequency"] != "weekly":
        values["weekday"] = None
    return validate_spec(ScheduleSpec(**values))


def _next_for(spec: ScheduleSpec, now: datetime) -> datetime | None:
    return compute_next_run(spec, now) if spec.enabled else None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _status(value: str) -> str:
    return " ".join(str(value).split())[:64] or "unknown"


class ScheduleStore:
    """PostgreSQL store for ``research_schedules`` (RLS: every call is tenant-scoped)."""

    def __init__(self, engine: Any) -> None:
        self._engine = engine

    @classmethod
    def from_env(cls) -> ScheduleStore:
        """Engine from ``ADR_DATABASE_URL``; fail closed with a short message (never the URL)."""
        from deep_research.scale.config import ScaleSettings

        url = ScaleSettings().secret("database_url")
        if not url:
            raise ScheduleStoreUnavailable("scheduled research requires ADR_DATABASE_URL (PostgreSQL)")
        from deep_research.persistence.sqlalchemy_repository import normalize_database_url

        try:
            engine = sa.create_engine(normalize_database_url(url), pool_pre_ping=True, future=True)
            with engine.connect() as conn:
                present = conn.execute(sa.text("SELECT to_regclass(:t)"), {"t": TABLE}).scalar()
        except Exception as exc:  # never chain driver text: it may contain the URL
            raise ScheduleStoreUnavailable(f"schedule store unreachable ({type(exc).__name__})") from None
        if not present:
            engine.dispose()
            raise ScheduleStoreUnavailable(
                "research_schedules table missing; apply Alembic revision 0009_research_schedules (needs owner approval)"
            )
        return cls(engine)

    def _tx(self, tenant_id: str) -> Any:
        from deep_research.tenancy.db import tenant_transaction

        if not tenant_id:
            raise PermissionError("tenant context required")
        return tenant_transaction(self._engine, tenant_id)

    @staticmethod
    def _row(row: Any) -> Schedule:
        data: dict[str, Any] = dict(row._mapping)
        data["id"] = str(data["id"])
        values: dict[str, Any] = {name: data.get(name) for name in _COLUMNS}
        return Schedule(**values)

    def list(self, tenant_id: str) -> builtins.list[Schedule]:
        with self._tx(tenant_id) as conn:
            rows = conn.execute(sa.text(f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} ORDER BY name"))
            return [self._row(r) for r in rows]

    def get(self, tenant_id: str, schedule_id: str) -> Schedule | None:
        if not valid_id(schedule_id):
            return None
        with self._tx(tenant_id) as conn:
            row = conn.execute(
                sa.text(f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} WHERE id = CAST(:id AS uuid)"), {"id": schedule_id}
            ).first()
            return self._row(row) if row is not None else None

    def create(self, tenant_id: str, spec: ScheduleSpec, *, now: datetime | None = None) -> Schedule:
        spec = validate_spec(spec)
        params = {"id": str(uuid.uuid4()), "tenant_id": tenant_id, **asdict(spec), "next_run_at": _next_for(spec, now or _utcnow())}
        try:
            with self._tx(tenant_id) as conn:
                row = conn.execute(
                    sa.text(
                        f"INSERT INTO {TABLE} (id, tenant_id, name, query, frequency, minute, hour, weekday, timezone, enabled, "
                        "next_run_at) VALUES (CAST(:id AS uuid), :tenant_id, :name, :query, :frequency, :minute, :hour, "
                        f":weekday, :timezone, :enabled, :next_run_at) RETURNING {', '.join(_COLUMNS)}"
                    ),
                    params,
                ).one()
                return self._row(row)
        except sa.exc.IntegrityError:
            raise DuplicateScheduleName("a schedule with this name already exists") from None

    def update(self, tenant_id: str, schedule_id: str, *, now: datetime | None = None, **fields: Any) -> Schedule | None:
        if not valid_id(schedule_id):
            return None
        try:
            with self._tx(tenant_id) as conn:
                row = conn.execute(
                    sa.text(f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} WHERE id = CAST(:id AS uuid) FOR UPDATE"), {"id": schedule_id}
                ).first()
                if row is None:
                    return None
                spec = _merged(self._row(row), fields)
                params = {"id": schedule_id, **asdict(spec), "next_run_at": _next_for(spec, now or _utcnow())}
                updated = conn.execute(
                    sa.text(
                        f"UPDATE {TABLE} SET name = :name, query = :query, frequency = :frequency, minute = :minute, "
                        "hour = :hour, weekday = :weekday, timezone = :timezone, enabled = :enabled, "
                        "next_run_at = :next_run_at, updated_at = now() "
                        f"WHERE id = CAST(:id AS uuid) RETURNING {', '.join(_COLUMNS)}"
                    ),
                    params,
                ).one()
                return self._row(updated)
        except sa.exc.IntegrityError:
            raise DuplicateScheduleName("a schedule with this name already exists") from None

    def delete(self, tenant_id: str, schedule_id: str) -> bool:
        if not valid_id(schedule_id):
            return False
        with self._tx(tenant_id) as conn:
            result = conn.execute(sa.text(f"DELETE FROM {TABLE} WHERE id = CAST(:id AS uuid)"), {"id": schedule_id})
            return bool(result.rowcount)

    def claim_due(self, now: datetime, limit: int = 10, tenant_ids: tuple[str, ...] | None = None) -> builtins.list[Schedule]:
        """Lock and advance up to ``limit`` due schedules; a claimed slot is never claimed twice."""
        claimed: builtins.list[Schedule] = []
        for tenant_id in tenant_ids or scheduler_tenants():
            remaining = max(0, int(limit) - len(claimed))
            if remaining == 0:
                break
            with self._tx(tenant_id) as conn:
                rows = conn.execute(
                    sa.text(
                        f"SELECT {', '.join(_COLUMNS)} FROM {TABLE} WHERE enabled AND next_run_at IS NOT NULL "
                        "AND next_run_at <= :now ORDER BY next_run_at LIMIT :limit FOR UPDATE SKIP LOCKED"
                    ),
                    {"now": now, "limit": remaining},
                ).all()
                for row in rows:
                    item = self._row(row)
                    nxt = compute_next_run(item.spec, now)
                    conn.execute(
                        sa.text(f"UPDATE {TABLE} SET next_run_at = :next, updated_at = now() WHERE id = CAST(:id AS uuid)"),
                        {"next": nxt, "id": item.id},
                    )
                    claimed.append(replace(item, next_run_at=nxt))
        return claimed

    def record_result(self, tenant_id: str, schedule_id: str, run_id: str | None, status: str, at: datetime) -> None:
        if not valid_id(schedule_id):
            return
        with self._tx(tenant_id) as conn:
            conn.execute(
                sa.text(
                    f"UPDATE {TABLE} SET last_run_at = :at, last_run_id = :run_id, last_status = :status, updated_at = now() "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"at": at, "run_id": (run_id or None) and str(run_id)[:64], "status": _status(status), "id": schedule_id},
            )


@dataclass
class InMemoryScheduleStore:
    """Process-local store with the same API (tests, offline demos). Not persistent."""

    rows: dict[str, Schedule] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def list(self, tenant_id: str) -> builtins.list[Schedule]:
        return sorted((s for s in self.rows.values() if s.tenant_id == tenant_id), key=lambda s: s.name)

    def get(self, tenant_id: str, schedule_id: str) -> Schedule | None:
        item = self.rows.get(schedule_id)
        return item if item is not None and item.tenant_id == tenant_id else None

    def _check_name(self, tenant_id: str, name: str, own_id: str | None = None) -> None:
        if any(s.tenant_id == tenant_id and s.name == name and s.id != own_id for s in self.rows.values()):
            raise DuplicateScheduleName("a schedule with this name already exists")

    def create(self, tenant_id: str, spec: ScheduleSpec, *, now: datetime | None = None) -> Schedule:
        spec = validate_spec(spec)
        at = now or _utcnow()
        with self._lock:
            self._check_name(tenant_id, spec.name)
            item = Schedule(str(uuid.uuid4()), tenant_id, **asdict(spec), next_run_at=_next_for(spec, at), created_at=at, updated_at=at)
            self.rows[item.id] = item
            return item

    def update(self, tenant_id: str, schedule_id: str, *, now: datetime | None = None, **fields: Any) -> Schedule | None:
        with self._lock:
            current = self.get(tenant_id, schedule_id)
            if current is None:
                return None
            spec = _merged(current, fields)
            self._check_name(tenant_id, spec.name, schedule_id)
            at = now or _utcnow()
            item = replace(current, **asdict(spec), next_run_at=_next_for(spec, at), updated_at=at)
            self.rows[schedule_id] = item
            return item

    def delete(self, tenant_id: str, schedule_id: str) -> bool:
        with self._lock:
            if self.get(tenant_id, schedule_id) is None:
                return False
            del self.rows[schedule_id]
            return True

    def claim_due(self, now: datetime, limit: int = 10, tenant_ids: tuple[str, ...] | None = None) -> builtins.list[Schedule]:
        tenants = tenant_ids or scheduler_tenants()
        claimed: builtins.list[Schedule] = []
        with self._lock:
            due = sorted(
                (
                    s
                    for s in self.rows.values()
                    if s.tenant_id in tenants and s.enabled and s.next_run_at is not None and s.next_run_at <= now
                ),
                key=lambda s: s.next_run_at or now,
            )
            for item in due[: max(0, int(limit))]:
                advanced = replace(item, next_run_at=compute_next_run(item.spec, now))
                self.rows[item.id] = advanced
                claimed.append(advanced)
        return claimed

    def record_result(self, tenant_id: str, schedule_id: str, run_id: str | None, status: str, at: datetime) -> None:
        with self._lock:
            item = self.get(tenant_id, schedule_id)
            if item is not None:
                self.rows[schedule_id] = replace(item, last_run_at=at, last_run_id=run_id, last_status=_status(status), updated_at=at)


__all__ = [
    "DEFAULT_TIMEZONE",
    "FREQUENCIES",
    "DuplicateScheduleName",
    "InMemoryScheduleStore",
    "Schedule",
    "ScheduleSpec",
    "ScheduleStore",
    "ScheduleStoreProtocol",
    "ScheduleStoreUnavailable",
    "compute_next_run",
    "describe",
    "scheduler_tenants",
    "spec_from_mapping",
    "valid_id",
    "validate_spec",
]
