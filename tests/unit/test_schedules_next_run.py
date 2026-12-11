"""Scheduled research: pure next-run maths, validation and labels (no database)."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from deep_research.control.schedules_store import (
    InMemoryScheduleStore,
    ScheduleSpec,
    compute_next_run,
    describe,
    spec_from_mapping,
    valid_id,
    validate_spec,
)

IST = timezone(timedelta(hours=5, minutes=30))
UTC = timezone.utc


BASE = ScheduleSpec(name="gold", query="gold market news", frequency="daily", minute=0, hour=8)


def _spec(**kw: object) -> ScheduleSpec:
    return replace(BASE, **kw)


def test_daily_later_today_in_ist() -> None:
    after = datetime(2026, 12, 11, 7, 0, tzinfo=IST)
    nxt = compute_next_run(_spec(), after)
    assert nxt == datetime(2026, 12, 11, 8, 0, tzinfo=IST)
    assert nxt.tzinfo == UTC and nxt.hour == 2 and nxt.minute == 30


def test_daily_rolls_to_tomorrow_and_is_strictly_after() -> None:
    exact = datetime(2026, 12, 11, 8, 0, tzinfo=IST)
    assert compute_next_run(_spec(), exact) == datetime(2026, 12, 12, 8, 0, tzinfo=IST)
    assert compute_next_run(_spec(), exact + timedelta(seconds=1)) == datetime(2026, 12, 12, 8, 0, tzinfo=IST)


def test_hourly_edge_minutes() -> None:
    spec = _spec(frequency="hourly", hour=None, minute=59)
    assert compute_next_run(spec, datetime(2026, 12, 11, 10, 58, tzinfo=IST)) == datetime(2026, 12, 11, 10, 59, tzinfo=IST)
    assert compute_next_run(spec, datetime(2026, 12, 11, 10, 59, tzinfo=IST)) == datetime(2026, 12, 11, 11, 59, tzinfo=IST)
    zero = _spec(frequency="hourly", hour=None, minute=0)
    assert compute_next_run(zero, datetime(2026, 12, 11, 23, 30, tzinfo=IST)) == datetime(2026, 12, 12, 0, 0, tzinfo=IST)


def test_weekly_monday_is_zero() -> None:
    spec = _spec(frequency="weekly", weekday=0, hour=9, minute=30)
    friday = datetime(2026, 12, 11, 12, 0, tzinfo=IST)  # 2026-12-11 is a Friday
    assert friday.weekday() == 4
    assert compute_next_run(spec, friday) == datetime(2026, 12, 14, 9, 30, tzinfo=IST)
    same_day_later = datetime(2026, 12, 14, 10, 0, tzinfo=IST)
    assert compute_next_run(spec, same_day_later) == datetime(2026, 12, 21, 9, 30, tzinfo=IST)


def test_utc_input_and_month_end() -> None:
    after = datetime(2026, 12, 31, 20, 0, tzinfo=UTC)  # 2027-01-01 01:30 IST
    assert compute_next_run(_spec(hour=1, minute=0), after) == datetime(2027, 1, 2, 1, 0, tzinfo=IST)


def test_other_timezone_is_respected() -> None:
    spec = _spec(timezone="UTC", hour=8)
    assert compute_next_run(spec, datetime(2026, 12, 11, 7, 0, tzinfo=UTC)) == datetime(2026, 12, 11, 8, 0, tzinfo=UTC)


def test_naive_after_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        compute_next_run(_spec(), datetime(2026, 12, 11, 7, 0))


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"name": "  "}, "name must not be empty"),
        ({"name": "x" * 121}, "at most 120"),
        ({"query": ""}, "query must not be empty"),
        ({"query": "q" * 4001}, "at most 4000"),
        ({"frequency": "monthly"}, "frequency must be one of"),
        ({"minute": 60}, "minute must be between 0 and 59"),
        ({"minute": -1}, "minute must be between"),
        ({"minute": True}, "minute must be a whole number"),
        ({"hour": None}, "hour is required for a daily"),
        ({"hour": 24}, "hour must be between 0 and 23"),
        ({"frequency": "weekly", "weekday": None}, "weekday is required"),
        ({"frequency": "weekly", "weekday": 7}, "weekday must be between 0 and 6"),
        ({"timezone": "Mars/Base"}, "unknown time zone"),
        ({"name": "a\x00b"}, "null characters"),
    ],
)
def test_validation_messages(changes: dict[str, object], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_spec(_spec(**changes))


def test_validation_normalises_text_and_drops_unused_fields() -> None:
    spec = validate_spec(_spec(name="  Gold  ", frequency="hourly", hour=7, weekday=3))
    assert spec.name == "Gold" and spec.hour is None and spec.weekday is None


def test_spec_from_mapping_rejects_unknown_and_missing() -> None:
    with pytest.raises(ValueError, match="unknown field"):
        spec_from_mapping({"name": "a", "query": "b", "frequency": "hourly", "minute": 1, "cron": "* * * * *"})
    with pytest.raises(ValueError, match="missing field"):
        spec_from_mapping({"name": "a"})


def test_describe_labels() -> None:
    assert describe(_spec()) == "Daily at 08:00 IST"
    assert describe(_spec(frequency="hourly", hour=None, minute=5)) == "Hourly at :05"
    assert describe(_spec(frequency="weekly", weekday=0, hour=9, minute=30)) == "Weekly Mon 09:30 IST"


def test_valid_id() -> None:
    assert valid_id("12345678-1234-1234-1234-123456789abc")
    assert not valid_id("../etc") and not valid_id("")


def test_in_memory_store_crud_isolation_and_claim() -> None:
    store = InMemoryScheduleStore()
    now = datetime(2026, 12, 11, 7, 0, tzinfo=IST)
    a = store.create("tenant-a", _spec(), now=now)
    assert a.next_run_at == datetime(2026, 12, 11, 8, 0, tzinfo=IST)
    with pytest.raises(ValueError, match="already exists"):
        store.create("tenant-a", _spec(), now=now)
    store.create("tenant-b", _spec(), now=now)  # same name, other tenant: allowed
    assert store.get("tenant-b", a.id) is None and store.update("tenant-b", a.id, enabled=False) is None
    assert not store.delete("tenant-b", a.id)
    due_at = datetime(2026, 12, 11, 8, 0, tzinfo=IST)
    claimed = store.claim_due(due_at, 10, ("tenant-a",))
    assert [c.id for c in claimed] == [a.id]
    assert claimed[0].next_run_at == datetime(2026, 12, 12, 8, 0, tzinfo=IST)
    assert store.claim_due(due_at, 10, ("tenant-a",)) == []  # never claimed twice
    off = store.update("tenant-a", a.id, enabled=False, now=due_at)
    assert off is not None and off.next_run_at is None
    assert store.delete("tenant-a", a.id) and store.list("tenant-a") == []
