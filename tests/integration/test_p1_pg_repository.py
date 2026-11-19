"""RT-6: Postgres session isolation, the first-insert race, pool limits, and SQLSTATE."""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from collections.abc import Iterator
from uuid import UUID

import pytest

_TRIALS = 30


def _require_url() -> str:
    url = os.environ.get("ADR_TEST_DATABASE_URL", "").strip()
    if url:
        return url
    if os.environ.get("ADR_REQUIRE_PG") == "1":
        pytest.fail("ADR_TEST_DATABASE_URL is required when ADR_REQUIRE_PG=1")
    pytest.skip("set ADR_TEST_DATABASE_URL to test real Postgres")


def _schema_engine(url: str, schema: str):  # type: ignore[no-untyped-def]
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import (
        SQLAlchemyResearchRepository,
        normalize_database_url,
    )

    normalized = normalize_database_url(url)
    admin = sa.create_engine(normalized, future=True)
    try:
        with admin.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        admin.dispose()
    engine = sa.create_engine(
        normalized,
        pool_pre_ping=True,
        future=True,
        connect_args={"options": f"-csearch_path={schema}", "connect_timeout": 10},
    )
    repo = SQLAlchemyResearchRepository(url, engine=engine)
    return sa, engine, repo


def _drop_schema(sa: object, url: str, schema: str) -> None:
    from deep_research.persistence.sqlalchemy_repository import normalize_database_url

    engine = sa.create_engine(normalize_database_url(url), future=True)  # type: ignore[attr-defined]
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))  # type: ignore[attr-defined]
    finally:
        engine.dispose()


def test_concurrent_first_insert() -> None:
    """30 trials, two threads, one new id. Both saves succeed and one row remains."""
    url = _require_url()
    schema = f"adr_test_{uuid.uuid4().hex}"
    sa, engine, repo = _schema_engine(url, schema)
    from tests.snapshots import make_snapshot

    failures: list[BaseException] = []
    try:
        repo.initialize()
        for trial in range(_TRIALS):
            snap = make_snapshot(session_id=UUID(int=trial + 1), request_id=UUID(int=50_000 + trial))
            barrier = threading.Barrier(2)
            errors: list[BaseException] = []

            def save() -> None:
                barrier.wait()
                try:
                    repo.save_session(snap)
                except BaseException as exc:  # noqa: BLE001 - record every loser
                    errors.append(exc)

            threads = [threading.Thread(target=save) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
                assert not thread.is_alive()
            failures.extend(errors)
            with engine.connect() as conn:
                count = conn.execute(
                    sa.text("SELECT COUNT(*) FROM research_sessions WHERE session_id = :sid"),
                    {"sid": str(snap.state.id)},
                ).scalar()
            assert count == 1, (trial, count, errors)
        assert failures == [], [(type(err).__name__, getattr(err, "error_code", None), str(err)) for err in failures]
    finally:
        engine.dispose()
        _drop_schema(sa, url, schema)


@pytest.fixture
def pg_repo() -> Iterator[tuple[object, object, object]]:
    url = _require_url()
    schema = f"adr_test_{uuid.uuid4().hex}"
    sa, engine, repo = _schema_engine(url, schema)
    try:
        yield url, engine, repo
    finally:
        engine.dispose()
        _drop_schema(sa, url, schema)


def test_session_isolation() -> None:
    from deep_research.persistence.contracts import PersistenceNotFoundError
    from tests.snapshots import make_snapshot

    url = _require_url()
    schema_a = f"adr_test_{uuid.uuid4().hex}"
    schema_b = f"adr_test_{uuid.uuid4().hex}"
    sa, engine_a, repo_a = _schema_engine(url, schema_a)
    _, engine_b, repo_b = _schema_engine(url, schema_b)
    try:
        snap_a = make_snapshot(session_id=UUID(int=11), request_id=UUID(int=12))
        snap_b = make_snapshot(session_id=UUID(int=13), request_id=UUID(int=14))
        other = make_snapshot(session_id=UUID(int=15), request_id=UUID(int=16))
        repo_a.save_session(snap_a)
        repo_a.save_session(other)
        repo_b.save_session(snap_b)
        assert repo_a.load_session(snap_a.state.id) == snap_a
        assert {item.state.id for item in repo_a.list_sessions()} == {snap_a.state.id, other.state.id}
        with pytest.raises(PersistenceNotFoundError):
            repo_a.load_session(snap_b.state.id)
        assert repo_a.delete_session(snap_a.state.id) is True
        assert repo_a.load_session(other.state.id) == other
        assert repo_b.load_session(snap_b.state.id) == snap_b
    finally:
        engine_a.dispose()
        engine_b.dispose()
        _drop_schema(sa, url, schema_a)
        _drop_schema(sa, url, schema_b)


def test_create_retrieve_update(pg_repo: tuple[object, object, object]) -> None:
    from deep_research.persistence.contracts import PersistenceConflictError
    from tests.snapshots import make_snapshot

    _, engine, repo = pg_repo
    snap = make_snapshot(session_id=UUID(int=21), request_id=UUID(int=22))
    repo.save_session(snap)
    with engine.connect() as conn:  # type: ignore[attr-defined]
        kind = conn.execute(
            __import__("sqlalchemy").text(
                "SELECT jsonb_typeof(payload) FROM research_sessions WHERE session_id = :sid"
            ),
            {"sid": str(snap.state.id)},
        ).scalar()
    assert kind == "object"
    assert repo.load_session(snap.state.id) == snap
    repo.save_session(snap)
    changed = snap.model_copy(deep=True)
    changed.evidence[0].content = "rewritten"
    with pytest.raises(PersistenceConflictError, match="historical evidence") as err:
        repo.save_session(changed)
    assert err.value.error_code == "immutable_history_conflict"
    allowed = snap.model_copy(deep=True)
    allowed.state.iteration_number = 2
    repo.save_session(allowed)
    assert repo.load_session(snap.state.id) == allowed


def test_concurrent_distinct_sessions(pg_repo: tuple[object, object, object]) -> None:
    from tests.snapshots import make_snapshot

    _, _, repo = pg_repo
    repo.initialize()
    snaps = [make_snapshot(session_id=UUID(int=100 + i), request_id=UUID(int=400 + i)) for i in range(20)]
    errors: list[BaseException] = []

    def save(snap: object) -> None:
        try:
            repo.save_session(snap)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    started = time.monotonic()
    threads = [threading.Thread(target=save, args=(snap,)) for snap in snaps]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    assert time.monotonic() - started < 30
    assert errors == []
    assert len(repo.list_sessions(limit=100)) == 20


def test_concurrent_updates(pg_repo: tuple[object, object, object]) -> None:
    from tests.snapshots import make_snapshot

    _, _, repo = pg_repo
    base = make_snapshot(session_id=UUID(int=31), request_id=UUID(int=32))
    repo.save_session(base)
    left = base.model_copy(deep=True)
    right = base.model_copy(deep=True)
    left.state.iteration_number = 4
    right.state.iteration_number = 5
    errors: list[BaseException] = []

    def save(snap: object) -> None:
        try:
            repo.save_session(snap)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=save, args=(snap,)) for snap in (left, right)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
        assert not thread.is_alive()
    assert errors == []
    final = repo.load_session(base.state.id)
    assert final in (left, right)
    assert final.evidence == base.evidence


def test_transaction_rollback(pg_repo: tuple[object, object, object], monkeypatch: pytest.MonkeyPatch) -> None:
    from deep_research.persistence.contracts import PersistenceError
    from tests.snapshots import make_snapshot

    _, _, repo = pg_repo
    snap = make_snapshot(session_id=UUID(int=41), request_id=UUID(int=42))
    repo.save_session(snap)

    def boom(_snapshot: object) -> str:
        raise PersistenceError("serialization refused", error_code="persistence_serialization_failed")

    monkeypatch.setattr("deep_research.persistence.sqlalchemy_repository._serialize", boom)
    changed = snap.model_copy(deep=True)
    changed.state.iteration_number = 3
    with pytest.raises(PersistenceError) as err:
        repo.save_session(changed)
    assert err.value.error_code == "persistence_serialization_failed"
    assert "@" not in str(err.value) and "adr_test_local_only" not in str(err.value)
    monkeypatch.undo()
    assert repo.load_session(snap.state.id) == snap


def test_error_sqlstate_mapping(pg_repo: tuple[object, object, object]) -> None:
    from sqlalchemy import text

    from deep_research.persistence.contracts import PersistenceError, PersistenceSchemaError
    from tests.snapshots import make_snapshot

    _, engine, repo = pg_repo
    first = make_snapshot(session_id=UUID(int=51), request_id=UUID(int=52))
    second = make_snapshot(session_id=UUID(int=53), request_id=UUID(int=52))
    repo.save_session(first)
    with engine.begin() as conn:  # type: ignore[attr-defined]
        conn.execute(text("ALTER TABLE research_sessions ADD CONSTRAINT uq_request UNIQUE (request_id)"))
    with pytest.raises(PersistenceError) as err:
        repo.save_session(second)
    assert err.value.details.get("sqlstate") == "23505"
    assert err.value.error_code == "persistence_write_failed"
    assert "adr_test_local_only" not in str(err.value)
    with engine.begin() as conn:  # type: ignore[attr-defined]
        conn.execute(repo.schema_table.update().values(version=999))  # type: ignore[attr-defined]
    fresh_type = type(repo)
    fresh = fresh_type(os.environ["ADR_TEST_DATABASE_URL"], engine=engine)
    with pytest.raises(PersistenceSchemaError) as schema_err:
        fresh.initialize()
    assert schema_err.value.error_code == "persistence_schema_mismatch"


def test_pool_limits_and_dispose() -> None:
    _require_url()
    import sqlalchemy as sa

    from deep_research.persistence.sqlalchemy_repository import (
        SQLAlchemyResearchRepository,
        normalize_database_url,
    )

    url = _require_url()
    name = f"adr-pool-{uuid.uuid4().hex[:8]}"
    repo = SQLAlchemyResearchRepository(url, pool_size=1, max_overflow=1, pool_timeout=1, application_name=name)
    held = []
    try:
        held.append(repo.engine.connect())
        held.append(repo.engine.connect())
        started = time.monotonic()
        with pytest.raises(sa.exc.TimeoutError):
            repo.engine.connect()
        assert time.monotonic() - started < 5
    finally:
        for conn in held:
            conn.close()
        repo.close()
    assert repo.engine.pool.checkedout() == 0
    probe = sa.create_engine(normalize_database_url(url), future=True)
    try:
        with probe.connect() as conn:
            rows = conn.execute(
                sa.text("SELECT pid FROM pg_stat_activity WHERE application_name = :name AND pid <> pg_backend_pid()"),
                {"name": name},
            ).all()
        assert rows == []
    finally:
        probe.dispose()


def test_connect_timeout() -> None:
    from deep_research.persistence.contracts import PersistenceError
    from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository

    _require_url()
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    repo = SQLAlchemyResearchRepository(f"postgresql://u:secretpw@127.0.0.1:{port}/db")
    started = time.monotonic()
    with pytest.raises(PersistenceError) as err:
        repo.initialize()
    assert time.monotonic() - started < 15
    assert "secretpw" not in str(err.value)
    assert err.value.error_code == "persistence_initialization_failed"


def test_stamp_legacy_create_all_preserves_rows() -> None:
    """A create_all database can be stamped at the baseline and still load its rows."""
    _require_url()
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    from deep_research.persistence.session_rules import serialize
    from deep_research.persistence.sqlalchemy_repository import normalize_database_url
    from tests.snapshots import make_snapshot

    url = _require_url()
    schema = f"adr_test_{uuid.uuid4().hex}"
    normalized = normalize_database_url(url)
    admin = sa.create_engine(normalized, future=True)
    try:
        with admin.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        admin.dispose()
    engine = sa.create_engine(
        normalized,
        future=True,
        connect_args={"options": f"-csearch_path={schema}"},
    )
    metadata = sa.MetaData()
    sa.Table(
        "schema_metadata",
        metadata,
        sa.Column("component", sa.String(64), primary_key=True),
        sa.Column("version", sa.Integer, nullable=False),
    )
    sessions = sa.Table(
        "research_sessions",
        metadata,
        sa.Column("session_id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("schema_version", sa.Integer, nullable=False),
        sa.Column("saved_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
    )
    metadata.create_all(engine)
    snaps = [make_snapshot(session_id=UUID(int=80 + i), request_id=UUID(int=90 + i)) for i in range(3)]
    with engine.begin() as conn:
        conn.execute(sa.text(
            "INSERT INTO schema_metadata(component, version) VALUES ('research_sessions', 1)"
        ))
        conn.execute(sessions.insert(), [
            {
                "session_id": str(snap.state.id),
                "request_id": str(snap.request.id),
                "status": snap.state.status,
                "schema_version": snap.schema_version,
                "saved_at": snap.saved_at.isoformat(),
                "payload": serialize(snap),
            }
            for snap in snaps
        ])
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    cfg = Config(os.path.join(root, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(root, "alembic"))
    previous = os.environ.get("ADR_ALEMBIC_SCHEMA")
    os.environ["ADR_ALEMBIC_SCHEMA"] = schema
    try:
        command.stamp(cfg, "head")
        command.upgrade(cfg, "head")
        from deep_research.persistence.sqlalchemy_repository import SQLAlchemyResearchRepository

        repo = SQLAlchemyResearchRepository(url, engine=engine)
        for snap in snaps:
            assert repo.load_session(snap.state.id) == snap
        extra = make_snapshot(session_id=UUID(int=88), request_id=UUID(int=89))
        repo.save_session(extra)
        assert repo.load_session(extra.state.id) == extra
        revised = snaps[0].model_copy(deep=True)
        revised.state.iteration_number = 2
        repo.save_session(revised)
        assert repo.load_session(revised.state.id) == revised
    finally:
        if previous is None:
            os.environ.pop("ADR_ALEMBIC_SCHEMA", None)
        else:
            os.environ["ADR_ALEMBIC_SCHEMA"] = previous
        engine.dispose()
        _drop_schema(sa, url, schema)
