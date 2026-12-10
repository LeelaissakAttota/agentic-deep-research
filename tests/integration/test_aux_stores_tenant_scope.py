"""Assistant, learning and span stores as a restricted role (DATA-01, SEC-06).

Real PostgreSQL only. The connection is ``SET ROLE adr_app`` (NOSUPERUSER,
NOBYPASSRLS, no DDL). Tenant A must not see tenant B's rows.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from pg_gate import pg_importorskip

sa = pg_importorskip("sqlalchemy")

from deep_research.assistant.store import AssistantStore  # noqa: E402
from deep_research.learning.lessons import LessonStore  # noqa: E402
from deep_research.persistence.pg_store import scope_schema  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import normalize_database_url  # noqa: E402
from deep_research.scale.spanstore import SpanStore  # noqa: E402
from deep_research.tenancy.context import TenantContext, reset_tenant_context, set_tenant_context  # noqa: E402

TENANT_A = "tenant-a-aux"
TENANT_B = "tenant-b-aux"
USER_A = "user-a-aux"
USER_B = "user-b-aux"


@pytest.fixture
def app_engine(pg_test_url: str) -> Iterator[sa.Engine]:
    """Engine whose sessions run as ``adr_app`` (no DDL, RLS enforced)."""
    engine = sa.create_engine(normalize_database_url(pg_test_url), pool_pre_ping=True)

    @sa.event.listens_for(engine, "connect")
    def _as_app(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET ROLE adr_app")
        finally:
            cursor.close()
        dbapi_connection.commit()

    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def restricted_stores(app_engine: sa.Engine, monkeypatch: pytest.MonkeyPatch) -> sa.Engine:
    import deep_research.persistence.pg_store as pg_store

    monkeypatch.setattr(pg_store, "shared_engine", lambda: app_engine)
    return app_engine


def _assert_restricted(engine: sa.Engine) -> None:
    with engine.connect() as conn:
        row = conn.execute(
            sa.text(
                "SELECT r.rolname, r.rolsuper, r.rolbypassrls, r.rolcreatedb "
                "FROM pg_roles r WHERE r.rolname = current_user"
            )
        ).one()
        assert row.rolname == "adr_app"
        assert row.rolsuper is False
        assert row.rolbypassrls is False
        with pytest.raises(sa.exc.ProgrammingError):
            conn.execute(sa.text("CREATE TABLE adr_runtime_ddl_probe (id integer)"))


def _span(run_id: str, span_id: str) -> dict[str, object]:
    return {
        "run_id": run_id,
        "trace_id": "t",
        "span_id": span_id,
        "parent_id": "",
        "name": "adr.agent",
        "start_ns": 1,
        "end_ns": 2,
        "status": "UNSET",
        "error": "",
        "attrs": {"k": "v"},
    }


def test_stores_work_as_restricted_role_without_ddl(restricted_stores: sa.Engine) -> None:
    _assert_restricted(restricted_stores)
    identifier = Path(f"adr_it/restricted/{uuid4().hex}")
    assistant = AssistantStore(identifier)
    chat_id = assistant.add_chat("run-r", "user", "hello from adr_app")
    assistant.put_json("profile", {"depth": "deep"})
    assert chat_id > 0
    assert assistant.chat_history("run-r")[0]["text"] == "hello from adr_app"
    assert assistant.get_json("profile") == {"depth": "deep"}

    lessons = LessonStore(identifier, max_lessons=10)
    lesson = lessons.add("Prefer restricted-role storage for tenant evidence", topic="scope")
    assert lesson is not None
    lessons.record_tool("web_search", True, 5.0)
    lessons.record_run("run-r", topic="scope", score=0.5, lessons_applied=1, metrics={"n": 1})
    assert lessons.note_identity("v1", "abc")[0]["version"] == "v1"
    assert lessons.all_lessons()[0].id == lesson.id
    assert lessons.tool_stats()[0]["calls"] == 1

    spans = SpanStore(identifier, "postgres")
    spans.write([_span("run-r", "s1")])
    assert [row["span_id"] for row in spans.load("run-r")] == ["s1"]


def test_tenant_cannot_read_other_tenant_aux_rows(restricted_stores: sa.Engine) -> None:
    """Same store key, two tenants. RLS and the views hide the other tenant."""
    identifier = Path(f"adr_it/tenants/{uuid4().hex}")
    store_key = scope_schema("assistant", identifier)
    token_a = set_tenant_context(TenantContext(tenant_id=TENANT_A, user_id=USER_A))
    try:
        assistant = AssistantStore(identifier)
        assistant.add_chat("run-a", "user", "secret-a")
        assistant.put_json("profile", {"who": "a"})
        lessons = LessonStore(identifier, max_lessons=10)
        stored = lessons.add("Prefer tenant A evidence over shared notes", topic="iso")
        assert stored is not None
        spans = SpanStore(identifier, "postgres")
        spans.write([_span("run-a", "span-a")])
    finally:
        reset_tenant_context(token_a)

    token_b = set_tenant_context(TenantContext(tenant_id=TENANT_B, user_id=USER_B))
    try:
        assistant_b = AssistantStore(identifier)
        assert assistant_b.chat_history("run-a") == []
        assert assistant_b.get_json("profile") is None
        assert LessonStore(identifier).all_lessons() == []
        assert SpanStore(identifier, "postgres").load("run-a") == []
        assistant_b.add_chat("run-b", "user", "secret-b")
    finally:
        reset_tenant_context(token_b)

    token_a = set_tenant_context(TenantContext(tenant_id=TENANT_A, user_id=USER_A))
    try:
        assert [row["text"] for row in AssistantStore(identifier).chat_history("run-a")] == ["secret-a"]
        assert AssistantStore(identifier).chat_history("run-b") == []
        assert LessonStore(identifier).all_lessons()[0].text.startswith("Prefer tenant A")
        assert SpanStore(identifier, "postgres").load("run-a")[0]["span_id"] == "span-a"
    finally:
        reset_tenant_context(token_a)

    with restricted_stores.connect() as conn:
        conn.execute(sa.text("SELECT set_config('app.current_tenant', :t, true)"), {"t": TENANT_B})
        conn.execute(sa.text("SELECT set_config('app.store_key', :k, true)"), {"k": store_key})
        visible = conn.execute(
            sa.text("SELECT text FROM adr_assistant_chat WHERE run_id = 'run-a'")
        ).all()
        assert visible == []
        own = conn.execute(
            sa.text("SELECT text FROM adr_assistant_chat WHERE run_id = 'run-b'")
        ).scalar()
        assert own == "secret-b"
        conn.execute(sa.text("SELECT set_config('app.current_tenant', :t, true)"), {"t": TENANT_A})
        stamped = conn.execute(sa.text("SELECT user_id FROM adr_assistant_chat WHERE run_id = 'run-a'")).scalar()
        assert stamped == USER_A
        conn.rollback()
