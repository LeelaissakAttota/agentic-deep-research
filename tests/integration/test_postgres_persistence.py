"""PostgreSQL-only persistence integration tests.

Every test connects to a real PostgreSQL instance (``ADR_TEST_DATABASE_URL``). No in-memory
substitute or mock repository is used; each test runs in its own schema on the test database.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from pg_gate import pg_importorskip

sa = pg_importorskip("sqlalchemy")

from deep_research.persistence.contracts import (  # noqa: E402
    PersistenceConflictError,
    PersistenceError,
    PersistenceNotFoundError,
    PersistenceSchemaError,
)
from deep_research.persistence.factory import build_session_repository  # noqa: E402
from deep_research.persistence.migrations import schema_version  # noqa: E402
from deep_research.persistence.sqlalchemy_repository import (  # noqa: E402
    DatabaseConfigurationError,
    SQLAlchemyResearchRepository,
)
from deep_research.scale.migrate import copy_sessions, export_sessions, import_sessions, main as migrate_main  # noqa: E402
from deep_research.tenancy.context import (  # noqa: E402
    TenantContext,
    reset_tenant_context,
    set_tenant_context,
)
from tests.unit.test_research_intelligence import make_snapshot  # noqa: E402


@pytest.fixture
def pg_scope(pg_test_url: str):
    """Create a unique schema and yield a URL pinned to it via psycopg's search_path option."""
    from uuid import uuid4 as _uuid4

    schema = "adr_it_" + _uuid4().hex
    bootstrap = sa.create_engine(pg_test_url)
    try:
        with bootstrap.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
    finally:
        bootstrap.dispose()
    try:
        yield f"{pg_test_url}?options=-csearch_path%3D{schema}", schema
    finally:
        cleanup = sa.create_engine(pg_test_url)
        try:
            with cleanup.begin() as conn:
                conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        finally:
            cleanup.dispose()


@pytest.fixture
def repo(pg_scope) -> SQLAlchemyResearchRepository:
    url, _ = pg_scope
    from tests.conftest import _alembic_upgrade_head

    _alembic_upgrade_head(url)  # D6: schema via Alembic; initialize() does no DDL
    r = SQLAlchemyResearchRepository(url, pool_size=2, max_overflow=1, pool_timeout=5)
    r.initialize()
    yield r
    r.dispose()


# --- A. Repository: CRUD, constraints, queries -----------------------------------------------
def test_repository_crud_constraints_and_queries(repo: SQLAlchemyResearchRepository) -> None:
    snap = make_snapshot()
    repo.save_session(snap)
    assert repo.load_session(snap.state.id) == snap
    repo.save_session(snap)  # idempotent upsert
    assert len(repo.list_sessions(limit=10)) == 1

    other = make_snapshot(session_id=UUID(int=12_001), request_id=UUID(int=12_002))
    repo.save_session(other)
    assert len(repo.list_sessions(limit=1)) == 1  # bounded query
    assert {s.state.id for s in repo.list_sessions()} == {snap.state.id, other.state.id}

    with pytest.raises(PersistenceNotFoundError):
        repo.load_session(uuid4())
    assert repo.delete_session(other.state.id) is True
    assert repo.delete_session(other.state.id) is False

    # A NOT NULL constraint is enforced by PostgreSQL, and the failed statement leaves no row.
    with pytest.raises(sa.exc.IntegrityError):
        with repo.engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO research_sessions (session_id, request_id, status, schema_version, saved_at, payload) "
                    "VALUES (:sid, :rid, 'x', 1, 'x', NULL)"
                ),
                {"sid": str(uuid4()), "rid": str(uuid4())},
            )
    with repo.engine.connect() as conn:
        count = conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar()
    assert count == 1


# --- B. Persistence: survives shutdown and restart -------------------------------------------
def test_state_survives_repository_restart(pg_scope) -> None:
    url, _ = pg_scope
    from tests.conftest import _alembic_upgrade_head

    _alembic_upgrade_head(url)  # D6: schema via Alembic; initialize() does no DDL
    first = SQLAlchemyResearchRepository(url)
    snap = make_snapshot()
    first.save_session(snap)
    first.dispose()  # application shutdown: pooled connections are released

    second = SQLAlchemyResearchRepository(url)  # fresh process/engine
    recovered = second.load_session(snap.state.id)
    assert recovered == snap
    with second.engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar() == 1

    # Re-saving the same session after restart updates it without creating a duplicate.
    updated = snap.model_copy(deep=True)
    updated.state.status = "failed"
    second.save_session(updated)
    assert second.load_session(snap.state.id).state.status == "failed"
    with second.engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM research_sessions")).scalar() == 1
    second.dispose()


# --- C. Transactions: commit, rollback, atomicity -------------------------------------------
def test_transaction_commit_and_rollback_are_atomic(repo: SQLAlchemyResearchRepository) -> None:
    snap = make_snapshot()
    repo.save_session(snap)  # committed

    sid = str(uuid4())
    with pytest.raises(RuntimeError):
        with repo.engine.begin() as conn:
            conn.execute(
                sa.text(
                    "INSERT INTO research_sessions (session_id, request_id, status, schema_version, saved_at, payload) "
                    "VALUES (:sid, :rid, 'running', 1, 'x', '{}')"
                ),
                {"sid": sid, "rid": str(uuid4())},
            )
            raise RuntimeError("simulated partial failure")
    with repo.engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM research_sessions WHERE session_id = :sid"), {"sid": sid}).scalar() == 0

    # A failed update rejected by the immutable-history rule must leave the original intact.
    changed = snap.model_copy(deep=True)
    changed.evidence[0].content = "rewritten evidence"
    with pytest.raises(PersistenceConflictError):
        repo.save_session(changed)
    assert repo.load_session(snap.state.id) == snap


# --- D. Concurrency: simultaneous sessions, writes, duplicates -------------------------------
def test_concurrent_sessions_and_duplicate_submissions(repo: SQLAlchemyResearchRepository) -> None:
    snapshots = [make_snapshot(session_id=UUID(int=20_000 + i), request_id=UUID(int=21_000 + i)) for i in range(8)]

    def save(snapshot) -> None:
        repo.save_session(snapshot)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(save, snapshots))
    assert len(repo.list_sessions(limit=100)) == 8
    for snap in snapshots:
        assert repo.load_session(snap.state.id) == snap

    # Eight simultaneous submissions for the SAME session id must not create duplicates.
    duplicate = make_snapshot(session_id=UUID(int=30_000), request_id=UUID(int=30_001))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _: repo.save_session(duplicate), range(8)))
    with repo.engine.connect() as conn:
        assert (
            conn.execute(
                sa.text("SELECT count(*) FROM research_sessions WHERE session_id = :sid"),
                {"sid": str(duplicate.state.id)},
            ).scalar()
            == 1
        )


def test_pool_exhaustion_times_out_then_recovers(pg_test_url: str, pg_scope) -> None:
    url, _ = pg_scope
    from tests.conftest import _alembic_upgrade_head

    _alembic_upgrade_head(url)  # D6: schema via Alembic; no runtime DDL
    repo = SQLAlchemyResearchRepository(url, pool_size=1, max_overflow=0, pool_timeout=1)
    repo.initialize()
    from threading import Event

    acquired = Event()
    release = Event()

    def hold_connection() -> None:
        with repo.engine.connect():
            acquired.set()
            release.wait(timeout=10)

    with ThreadPoolExecutor(max_workers=2) as pool:
        holder = pool.submit(hold_connection)
        assert acquired.wait(timeout=5)
        with pytest.raises(Exception):  # pool timeout surfaces as an error, never a fallback
            repo.load_session(uuid4())
        release.set()
        holder.result(timeout=10)
    # Pool recovered after the holder released its connection.
    with pytest.raises(PersistenceNotFoundError):
        repo.load_session(uuid4())
    repo.dispose()


# --- E. Recovery: failure behavior, reconnection ---------------------------------------------
def test_connection_failure_fails_closed_and_recovery_succeeds(pg_scope) -> None:
    url, _ = pg_scope
    bad = SQLAlchemyResearchRepository("postgresql+psycopg://u:pw@127.0.0.1:1/db", connect_timeout=1)
    with pytest.raises(PersistenceError) as err:
        bad.initialize()
    assert "ADR_DATABASE_URL" in str(err.value) and "pw" not in str(err.value)
    bad.dispose()

    from tests.conftest import _alembic_upgrade_head

    _alembic_upgrade_head(url)  # D6: schema via Alembic; no runtime DDL
    good = SQLAlchemyResearchRepository(url)
    good.ping()  # health check reports real connectivity
    good.save_session(make_snapshot(session_id=UUID(int=40_001), request_id=UUID(int=40_002)))
    assert len(good.list_sessions()) == 1
    good.dispose()


def test_missing_url_never_creates_a_local_store(pg_test_url: str, monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(DatabaseConfigurationError):
        build_session_repository()
    assert list(tmp_path.iterdir()) == []


# --- F. Migrations: fresh setup, validation, safe forward upgrade -----------------------------
def test_migration_validation_and_forward_upgrade(pg_scope) -> None:
    url, _ = pg_scope
    from tests.conftest import _alembic_upgrade_head

    # D6: Alembic-only. An empty schema is rejected (not silently created).
    engine = sa.create_engine(url)
    assert schema_version(engine) == 0
    with pytest.raises(PersistenceSchemaError):
        SQLAlchemyResearchRepository(url, engine=engine).initialize()
    engine.dispose()

    # Schema is applied by Alembic upgrade head, not runtime DDL.
    _alembic_upgrade_head(url)
    repo = SQLAlchemyResearchRepository(url)
    repo.initialize()  # verifies head; performs no DDL
    assert schema_version(repo.engine) == 1
    repo.save_session(make_snapshot(session_id=UUID(int=50_001), request_id=UUID(int=50_002)))

    # initialize() is read-only; a re-run does not rewrite data and keeps version 1.
    fresh = SQLAlchemyResearchRepository(url)
    fresh.initialize()
    assert schema_version(fresh.engine) == 1
    assert len(fresh.list_sessions()) == 1

    # A database stopped at Alembic 0004 is rejected; no data is deleted or reset.
    with fresh.engine.begin() as conn:
        conn.execute(sa.text("UPDATE alembic_version SET version_num = '0004_tenant_jobs'"))
    newer = SQLAlchemyResearchRepository(url)
    with pytest.raises(PersistenceSchemaError):
        newer.initialize()
    with fresh.engine.begin() as conn:
        conn.execute(sa.text("UPDATE alembic_version SET version_num = '0006_p0_2_tenant_context_rls'"))
    assert len(fresh.list_sessions()) == 1
    fresh.dispose()
    newer.dispose()


# --- Migration CLI against real PostgreSQL ---------------------------------------------------
def test_migration_cli_export_import_and_copy(pg_scope, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    url, _ = pg_scope
    from tests.conftest import _alembic_upgrade_head

    _alembic_upgrade_head(url)  # D6: schema via Alembic; no runtime DDL
    src = SQLAlchemyResearchRepository(url)
    snap = make_snapshot(session_id=UUID(int=60_001), request_id=UUID(int=60_002))
    src.save_session(snap)
    out = tmp_path / "sessions.jsonl"

    assert migrate_main(["export", "--from", url, "--out", str(out)]) == 0
    assert len(out.read_text(encoding="utf-8").splitlines()) == 1
    assert export_sessions(src, out) == 1
    assert copy_sessions(src, src) == 1  # idempotent upsert
    assert import_sessions(src, out) == 1
    assert len(src.list_sessions()) == 1
    printed = capsys.readouterr().out
    assert "exported 1" in printed
    src.dispose()


# --- F-04: citation source/evidence IDs survive PostgreSQL persistence ------------------------
def test_citation_ids_survive_postgres_round_trip(repo: SQLAlchemyResearchRepository) -> None:
    from deep_research.verification.citation_verification import build_citation_verification

    source_id = "11111111-1111-4111-8111-111111111111"
    evidence_id = "22222222-2222-4222-8222-222222222222"
    claim = "Heat pumps keep COP above 2 at -15 C"
    excerpt = "Field trials confirm heat pumps keep COP above 2 at -15 C."
    report = {
        "verification": {"claims": [{"claim": claim, "citations": [1], "section": "Findings", "verdict": "supported"}], "counts": {}},
        "citations": [
            {"number": 1, "source_id": source_id, "url": "https://example.test/heat-pumps", "title": "Field trial", "excerpt": excerpt}
        ],
        "claim_evidence_map": {
            "claims": [
                {
                    "claim_text": claim,
                    "claim_id": evidence_id,
                    "evidence": [
                        {"evidence_id": evidence_id, "source_id": source_id, "availability": "available", "relation": "supporting"}
                    ],
                }
            ],
            "unmapped_claims": [],
        },
    }
    verification = build_citation_verification(report)
    assert verification["claims"][0]["status"] == "verified"

    snapshot = make_snapshot().model_copy(update={"report_metadata": {"citation_verification": verification}})
    repo.save_session(snapshot)
    restored = repo.load_session(snapshot.state.id)
    record = restored.report_metadata["citation_verification"]["claims"][0]["matched_records"][0]
    assert record["source_id"] == source_id
    assert record["evidence_id"] == evidence_id
    assert record["evidence_id"] != record["source_id"]


# --- G. Tenant ownership on the real PostgreSQL repository ----------------------------------
def _as_tenant(tenant_id: str):
    from contextlib import contextmanager

    @contextmanager
    def _ctx():
        token = set_tenant_context(TenantContext(tenant_id=tenant_id, user_id="user-1"))
        try:
            yield
        finally:
            reset_tenant_context(token)

    return _ctx()


def test_tenant_owned_session_round_trips_and_foreign_access_is_denied(
    repo: SQLAlchemyResearchRepository,
) -> None:
    snap = make_snapshot(session_id=UUID(int=70_001), request_id=UUID(int=70_002))
    with _as_tenant("tenant-a"):
        repo.save_session(snap)
        assert repo.load_session(snap.state.id) == snap
    assert repo.session_tenant_id(snap.state.id) == "tenant-a"

    with _as_tenant("tenant-b"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            repo.load_session(snap.state.id)
        with pytest.raises(PermissionError, match="cross-tenant"):
            repo.save_session(snap)


def test_legacy_null_owner_row_is_denied_to_tenant_caller(repo: SQLAlchemyResearchRepository) -> None:
    snap = make_snapshot(session_id=UUID(int=71_001), request_id=UUID(int=71_002))
    repo.save_session(snap)  # no tenant context: legacy row with NULL owner
    assert repo.session_tenant_id(snap.state.id) is None

    with _as_tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            repo.load_session(snap.state.id)
        with pytest.raises(PermissionError, match="cross-tenant"):
            repo.save_session(snap)


def test_ownership_is_rechecked_when_the_row_owner_changes(repo: SQLAlchemyResearchRepository) -> None:
    snap = make_snapshot(session_id=UUID(int=72_001), request_id=UUID(int=72_002))
    with _as_tenant("tenant-a"):
        repo.save_session(snap)
    with repo.engine.begin() as conn:
        conn.execute(
            sa.text("UPDATE research_sessions SET tenant_id = :tid WHERE session_id = :sid"),
            {"tid": "tenant-b", "sid": str(snap.state.id)},
        )
    with _as_tenant("tenant-a"):
        with pytest.raises(PermissionError, match="cross-tenant"):
            repo.load_session(snap.state.id)
