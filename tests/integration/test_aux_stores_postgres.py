"""Real-PostgreSQL integration tests for the assistant, lessons and span/trace stores.

No in-memory substitute or mock repository is used. Each test uses freshly derived
PostgreSQL schemas and drops only those schemas on teardown.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from pg_gate import pg_importorskip

sa = pg_importorskip("sqlalchemy")

from deep_research.assistant.notes import NotesService  # noqa: E402
from deep_research.assistant.profile import load_profile, save_profile  # noqa: E402
from deep_research.assistant.share import ShareService  # noqa: E402
from deep_research.assistant.store import AssistantStore  # noqa: E402
from deep_research.learning.lessons import LessonStore  # noqa: E402
from deep_research.persistence.contracts import PersistenceError  # noqa: E402
from deep_research.persistence.pg_store import scope_schema, shared_engine  # noqa: E402
from deep_research.scale.spanstore import SpanStore  # noqa: E402


@pytest.fixture
def store_id(pg_test_url: str):
    """Yield a factory producing unique legacy-style identifiers; drop their schemas afterwards."""
    identifiers: list[tuple[str, Path]] = []

    def make(kind: str) -> Path:
        identifier = Path(f"adr_it/{kind}/{uuid4().hex}")
        identifiers.append((kind, identifier))
        return identifier

    yield make

    tables = {
        "assistant": (
            "adr_assistant_chat",
            "adr_assistant_kv",
            "adr_assistant_notes",
            "adr_assistant_reminders",
            "adr_assistant_shares",
        ),
        "learning": (
            "adr_lessons",
            "adr_tool_stats",
            "adr_learning_runs",
            "adr_identity_versions",
        ),
        "tracing": ("adr_spans",),
    }
    for kind, identifier in identifiers:
        store_key = scope_schema(kind, identifier)
        with shared_engine().begin() as conn:
            for table in tables[kind]:
                conn.execute(
                    sa.text(f"DELETE FROM {table} WHERE store_key = :key"),
                    {"key": store_key},
                )


def _span(rid: str, sid: str, end_ns: int) -> dict[str, object]:
    return {
        "run_id": rid,
        "trace_id": "t",
        "span_id": sid,
        "parent_id": "",
        "name": "adr.agent",
        "start_ns": end_ns - 1,
        "end_ns": end_ns,
        "status": "UNSET",
        "error": "",
        "attrs": {"k": "v"},
    }


# --- Assistant store ---------------------------------------------------------------------------
def test_assistant_store_crud_constraints_and_recovery(store_id) -> None:
    identifier = store_id("assistant")
    store = AssistantStore(identifier)
    assert not identifier.exists()  # no local database file

    with pytest.raises(ValueError):
        store.add_chat("r", "system", "not allowed")
    first = store.add_chat("r", "user", "hello")
    store.add_chat("r", "assistant", "hi")
    assert first > 0 and len(store.chat_history("r")) == 2
    assert [m["role"] for m in store.chat_history("r", limit=1)] == ["assistant"]

    store.put_json("profile", {"default_depth": "deep"})
    assert store.get_json("profile") == {"default_depth": "deep"}
    save_profile(store, {"saved_topics": ["solar"]})
    assert load_profile(store).saved_topics == ["solar"]

    notes = NotesService(store)
    note = notes.add_note("r", "remember this")
    assert notes.get_note(note["id"])["text"] == "remember this"
    notes.edit_note(note["id"], "edited")
    assert notes.get_note(note["id"])["text"] == "edited"
    reminder = notes.add_reminder("follow up", "2026-12-01T00:00:00+00:00", "r")
    assert notes.list_reminders()[0]["id"] == reminder["id"]
    notes.set_done(reminder["id"], True)
    assert notes.list_reminders() == []
    notes.delete_note(note["id"])
    notes.delete_reminder(reminder["id"])
    with pytest.raises(KeyError):
        notes.delete_note(note["id"])

    share, token = ShareService(store).create("r", {"title": "T", "content": "body"})
    info = ShareService(store).info(share["id"])
    assert info["id"] == share["id"] and token not in str(info)
    assert ShareService(store).open(share["id"], token) is not None

    # Restart recovery: a fresh store instance using the same identifier sees the same data.
    recovered = AssistantStore(identifier)
    assert recovered.get_json("profile")["saved_topics"] == ["solar"]
    assert len(recovered.chat_history("r")) == 2
    assert recovered.get_json("missing") is None

    # Primary key constraint on kv is enforced by PostgreSQL.
    with pytest.raises(sa.exc.IntegrityError):
        with recovered.connect() as db:
            db.execute("INSERT INTO kv (key, value) VALUES (?, ?)", ("profile", "duplicate"))


def test_assistant_store_transactions_and_concurrency(store_id) -> None:
    store = AssistantStore(store_id("assistant"))
    store.put_json("counter", {"value": 0})

    with pytest.raises(RuntimeError):
        with store.connect() as db:
            db.execute("UPDATE kv SET value = ? WHERE key = ?", ('{"value": 9}', "counter"))
            raise RuntimeError("simulated failure")
    assert store.get_json("counter") == {"value": 0}  # rolled back

    def add(index: int) -> int:
        return store.add_chat("concurrent", "user", f"message {index}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        ids = list(pool.map(add, range(16)))
    assert len(set(ids)) == 16
    assert len(store.chat_history("concurrent", limit=100)) == 16


def test_assistant_store_fails_closed_without_postgresql(store_id, monkeypatch) -> None:
    monkeypatch.setenv("ADR_DATABASE_URL", "postgresql+psycopg://u:pw@127.0.0.1:1/db")
    with pytest.raises(PersistenceError):
        AssistantStore(store_id("assistant"))


# --- Lessons store -----------------------------------------------------------------------------
def test_lessons_store_crud_constraints_and_recovery(store_id) -> None:
    identifier = store_id("learning")
    store = LessonStore(identifier, max_lessons=10)
    assert not identifier.exists()

    lesson = store.add("Prefer solar battery storage reliability evidence", topic="solar", run_id="r1")
    assert lesson is not None and store.all_lessons() == [lesson]
    store.mark_used([lesson.id])
    store.set_enabled(lesson.id, False)
    assert store.all_lessons(include_disabled=False) == []
    store.set_enabled(lesson.id, True)
    assert store.retrieve("solar battery storage", "solar")

    store.record_tool("web_search", True, 12.5)
    store.record_tool("web_search", False, 30.0, "timeout")
    stats = store.tool_stats()
    assert stats[0]["calls"] == 2 and stats[0]["success_rate"] == 0.5
    assert store.rank_tools(["web_search"])[0] == ["web_search"]

    store.record_run("r1", topic="solar", score=0.8, lessons_applied=1, metrics={"iterations": 2})
    assert store.runs()[0]["metrics"] == {"iterations": 2}
    assert store.note_identity("v1", "abc")[0]["version"] == "v1"

    recovered = LessonStore(identifier, max_lessons=10)
    restored = recovered.all_lessons()
    assert len(restored) == 1 and restored[0].id == lesson.id and restored[0].usage_count == 1
    assert recovered.tool_stats() == stats
    with pytest.raises(sa.exc.IntegrityError):
        with recovered._conn() as db:
            db.execute("INSERT INTO lessons (id, text, topic) VALUES (?, ?, ?)", (lesson.id, "dup", "solar"))


def test_lessons_store_transactions_and_concurrency(store_id) -> None:
    store = LessonStore(store_id("learning"))
    with pytest.raises(RuntimeError):
        with store._conn() as db:
            db.execute("UPDATE lessons SET confidence = ? WHERE id = ?", (0.95, "missing"))
            db.execute("INSERT INTO lessons (id, text, topic) VALUES (?, ?, ?)", ("tx-1", "transaction test lesson", "t"))
            raise RuntimeError("simulated failure")
    assert store.all_lessons() == []

    def add(index: int) -> object:
        return store.add(f"Prefer evidence source number {index} for deterministic research", topic=f"t{index}")

    with ThreadPoolExecutor(max_workers=6) as pool:
        lessons = list(pool.map(add, range(12)))
    assert all(lesson is not None for lesson in lessons)
    assert len(store.all_lessons()) == 12


def test_lessons_store_fails_closed_without_postgresql(store_id, monkeypatch) -> None:
    monkeypatch.setenv("ADR_DATABASE_URL", "postgresql+psycopg://u:pw@127.0.0.1:1/db")
    with pytest.raises(PersistenceError):
        LessonStore(store_id("learning"))


# --- Span/trace store --------------------------------------------------------------------------
def test_span_store_crud_constraints_and_recovery(store_id) -> None:
    identifier = store_id("tracing")
    store = SpanStore(identifier, "postgres")
    assert not identifier.exists()

    now = int(time.time() * 1e9)
    store.write([_span("run1", "a", now), _span("run1", "b", now + 10), _span("run2", "c", now)])
    store.write([_span("run1", "a", now + 20)])  # upsert by (run_id, span_id)
    rows = store.load("run1")
    # load() orders by start_ns; the upserted span 'a' now starts later than 'b'.
    assert [r["span_id"] for r in rows] == ["b", "a"]
    assert rows[1]["end_ns"] == now + 20 and rows[1]["attrs"] == {"k": "v"}
    assert store.load("missing") == []

    recovered = SpanStore(identifier, "postgres")
    assert len(recovered.load("run1")) == 2
    recovered.max_runs = 1  # run1 is the newest by end_ns, so the old run2 is pruned
    assert recovered.prune(now=time.time() + 10_000) == ["run2"]
    assert recovered.load("run2") == [] and len(recovered.load("run1")) == 2

    with pytest.raises(ValueError):
        SpanStore(identifier, "file")


def test_span_store_transactions_and_concurrency(store_id) -> None:
    store = SpanStore(store_id("tracing"), "postgres", max_runs=0)
    now = int(time.time() * 1e9)

    original = store.write

    def failing_write(rows):
        original(rows)
        raise RuntimeError("simulated failure")

    # A failure after a successful insert is outside the store's transaction; verify the rows are
    # still queryable and that a rolled-back raw transaction leaves no partial state.
    with pytest.raises(RuntimeError):
        failing_write([_span("tx", "a", now)])
    assert len(store.load("tx")) == 1
    with pytest.raises(RuntimeError):
        with store._connect() as db:
            db.execute("INSERT INTO spans (run_id, span_id) VALUES (?, ?)", ("rolled", "b"))
            raise RuntimeError("simulated failure")
    assert store.load("rolled") == []

    def write(index: int) -> None:
        store.write([_span("concurrent", f"s{index}", now + index)])

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(20)))
    assert len(store.load("concurrent")) == 20


def test_span_store_fails_closed_without_postgresql(store_id, monkeypatch) -> None:
    monkeypatch.setenv("ADR_DATABASE_URL", "postgresql+psycopg://u:pw@127.0.0.1:1/db")
    with pytest.raises(PersistenceError):
        SpanStore(store_id("tracing"), "postgres")
