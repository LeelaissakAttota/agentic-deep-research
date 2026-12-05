"""Integration tests for the provisioning/seed scripts.

Real PostgreSQL only: the test database named by ``ADR_TEST_DATABASE_URL``
(the project's test database is ``adr_test_v2`` on port 5433). Every test uses
a throw-away schema created by the ``tests.conftest.pg_schema`` helper and the
schema is dropped afterwards. Nothing here touches port 5434 or a non-test DB.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
import psycopg
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[2]
SEED_SCRIPT = ROOT / "scripts" / "seed_demo_tenant.py"
CHECK_SCRIPT = ROOT / "scripts" / "check_app_role.py"
PROVISION_SQL = ROOT / "scripts" / "provision_app_role.sql"

DEMO_SLUG = "demo"


def _schema_url(pg_test_url: str, schema: str) -> str:
    separator = "&" if "?" in pg_test_url else "?"
    return f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"


def _psql_url(url: str) -> str:
    """libpq does not know the SQLAlchemy ``+psycopg`` driver suffix."""
    return url.replace("postgresql+psycopg://", "postgresql://")


def _env(url: str) -> dict[str, str]:
    env = os.environ.copy()
    env["ADR_DATABASE_URL"] = url
    python_path = str(ROOT / "src")
    if env.get("PYTHONPATH"):
        python_path += os.pathsep + env["PYTHONPATH"]
    env["PYTHONPATH"] = python_path
    return env


def _run(script: Path, url: str, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *extra],
        cwd=ROOT,
        env=_env(url),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _output_ids(output: str) -> dict[str, str]:
    ids: dict[str, str] = {}
    for line in output.splitlines():
        if line.startswith("DEMO_TENANT_ID="):
            ids["tenant"] = line.split("=", 1)[1]
        elif line.startswith("USER["):
            role, _, value = line[5:].partition("]=")
            ids[role] = value
    return ids


@pytest.fixture
def migrated_schema(pg_test_url: str, pg_schema: tuple[sa.Engine, str]) -> tuple[sa.Engine, str]:
    """Create an isolated schema and apply Alembic 0003-0006c to it."""
    from tests.conftest import _alembic_upgrade_head

    engine, schema = pg_schema
    url = _schema_url(pg_test_url, schema)
    _alembic_upgrade_head(url)
    return engine, url


def test_seed_refuses_without_database_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ADR_DATABASE_URL", raising=False)
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "src")
    result = subprocess.run(
        [sys.executable, str(SEED_SCRIPT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 2
    assert "ADR_DATABASE_URL" in result.stderr
    assert "postgresql" not in result.stdout.lower()


def test_seed_is_idempotent(migrated_schema: tuple[sa.Engine, str]) -> None:
    engine, url = migrated_schema

    first = _run(SEED_SCRIPT, url)
    assert first.returncode == 0, first.stderr
    second = _run(SEED_SCRIPT, url)
    assert second.returncode == 0, second.stderr

    first_ids = _output_ids(first.stdout)
    second_ids = _output_ids(second.stdout)
    assert first_ids == second_ids
    assert set(first_ids) == {"tenant", "owner", "admin", "researcher", "viewer"}
    # The output is identifiers and the env-var format only: no URL or secrets.
    assert "postgresql" not in first.stdout.lower()
    assert "password" not in first.stdout.lower()

    with engine.connect() as conn:
        assert conn.execute(sa.text("SELECT count(*) FROM adr_tenants")).scalar_one() == 1
        assert conn.execute(sa.text("SELECT count(*) FROM adr_users")).scalar_one() == 4
        assert conn.execute(sa.text("SELECT count(*) FROM adr_memberships")).scalar_one() == 4


def test_app_role_cannot_see_other_tenant(migrated_schema: tuple[sa.Engine, str]) -> None:
    engine, url = migrated_schema
    seeded = _run(SEED_SCRIPT, url)
    assert seeded.returncode == 0, seeded.stderr
    tenant_a = _output_ids(seeded.stdout)["tenant"]
    tenant_b = str(uuid.uuid4())

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO adr_tenants (tenant_id, name, slug, status, created_at, updated_at) "
                "VALUES (:tid, 'Other Tenant', :slug, 'active', now(), now())"
            ),
            {"tid": tenant_b, "slug": f"other-{tenant_b[:8]}"},
        )
        for tid, action in ((tenant_a, "a"), (tenant_b, "b")):
            conn.execute(
                sa.text("INSERT INTO adr_audit_logs (audit_id, tenant_id, action, outcome) VALUES (:aid, :tid, :action, 'success')"),
                {"aid": str(uuid.uuid4()), "tid": tid, "action": action},
            )

    with engine.connect() as conn:
        conn.execute(sa.text("SET ROLE adr_app"))
        conn.execute(sa.text("SELECT set_config('app.current_tenant', :tid, true)"), {"tid": tenant_a})
        visible = conn.execute(sa.text("SELECT tenant_id FROM adr_audit_logs ORDER BY tenant_id")).scalars().all()
        assert visible == [tenant_a]

        with pytest.raises(sa.exc.ProgrammingError) as info:
            conn.execute(
                sa.text("INSERT INTO adr_audit_logs (audit_id, tenant_id, action, outcome) VALUES (:aid, :tid, 'b', 'success')"),
                {"aid": str(uuid.uuid4()), "tid": tenant_b},
            )
        assert "row-level security" in str(info.value).lower()
        conn.rollback()


@pytest.mark.skipif(shutil.which("psql") is None, reason="psql client not available")
def test_provision_sql_and_check_app_role(migrated_schema: tuple[sa.Engine, str]) -> None:
    _, url = migrated_schema
    password = "test-" + uuid.uuid4().hex
    provision = [
        "psql",
        _psql_url(url),
        "-X",
        "-q",
        "-v",
        f"app_password={password}",
        "-f",
        str(PROVISION_SQL),
    ]

    first = subprocess.run(provision, capture_output=True, text=True, timeout=60, check=False)
    assert first.returncode == 0, first.stderr
    second = subprocess.run(provision, capture_output=True, text=True, timeout=60, check=False)
    assert second.returncode == 0, second.stderr

    check = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT)],
        cwd=ROOT,
        env=_env(url),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert check.returncode == 0, check.stdout + check.stderr

    # The provisioned role can log in and fails closed with no tenant context.
    parsed = make_url(url)
    try:
        with psycopg.connect(
            host=parsed.host,
            port=parsed.port,
            dbname=parsed.database,
            user="adr_app",
            password=password,
            options=parsed.query.get("options"),
            connect_timeout=10,
        ) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT current_user")
                assert cur.fetchone()[0] == "adr_app"
                cur.execute("SELECT count(*) FROM adr_audit_logs")
                assert cur.fetchone()[0] == 0
    except Exception as exc:  # noqa: BLE001 - do not let a URL leak into the failure
        pytest.fail(f"could not connect/log in as adr_app: {type(exc).__name__}")
