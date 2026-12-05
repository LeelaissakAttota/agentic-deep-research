"""Create one idempotent demo tenant with one user per role.

Usage (placeholders only):

    export ADR_DATABASE_URL='postgresql://<user>:<password>@<host>:<port>/<dbname>'
    uv run python scripts/seed_demo_tenant.py

The script uses the app's tenancy models and ``provision_tenant``. It must run
with a connection that can write the admin-only ``adr_tenants`` and
``adr_users`` tables (the migration/admin role); the restricted ``adr_app``
runtime role has no grants on those tables and must not be used.

It is idempotent: the tenant is looked up by its deterministic slug and each
user by email, so a second run reuses the same rows and changes no counts.

It prints only non-secret identifiers and the format of the token-binding env
var. It never prints the database URL, a password, or a token.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from typing import Any, cast

import sqlalchemy as sa
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from deep_research.persistence.sqlalchemy_repository import normalize_database_url
from deep_research.tenancy.models import Role, memberships, new_id, tenants, users
from deep_research.tenancy.service import provision_tenant

DEMO_TENANT_SLUG = "demo"
DEMO_TENANT_NAME = "Demo Tenant"
DEMO_USERS: tuple[tuple[Role, str], ...] = (
    (Role.OWNER, "owner@demo.local"),
    (Role.ADMIN, "admin@demo.local"),
    (Role.RESEARCHER, "researcher@demo.local"),
    (Role.VIEWER, "viewer@demo.local"),
)
TOKEN_BINDING_ENV = "DEEP_RESEARCH_API_TOKEN_TENANTS"


class SeedError(RuntimeError):
    """Raised when the demo seed cannot run safely."""


def _database_url() -> str:
    raw = os.environ.get("ADR_DATABASE_URL", "").strip()
    if not raw:
        raise SeedError("ADR_DATABASE_URL is not set; refusing to seed")
    return raw


def _existing_tenant_id(engine: sa.Engine, slug: str) -> str | None:
    with engine.connect() as conn:
        row = conn.execute(select(tenants.c.tenant_id).where(tenants.c.slug == slug)).first()
    return cast(str, row[0]) if row is not None else None


def _existing_user_id(engine: sa.Engine, email: str) -> str | None:
    with engine.connect() as conn:
        row = conn.execute(select(users.c.user_id).where(users.c.email == email)).first()
    return cast(str, row[0]) if row is not None else None


def _ensure_user(engine: sa.Engine, email: str) -> str:
    existing = _existing_user_id(engine, email)
    if existing is not None:
        return existing
    user_id = new_id()
    with engine.begin() as conn:
        conn.execute(users.insert().values(user_id=user_id, email=email))
    return user_id


def _ensure_membership(engine: sa.Engine, tenant_id: str, user_id: str, role: Role) -> None:
    """Insert the demo membership, or re-assert its role on a rerun."""
    stmt = (
        pg_insert(memberships)
        .values(
            membership_id=new_id(),
            tenant_id=tenant_id,
            user_id=user_id,
            role=role.value,
            status="active",
        )
        .on_conflict_do_update(
            index_elements=["tenant_id", "user_id"],
            set_={"role": role.value, "status": "active"},
        )
    )
    with engine.begin() as conn:
        conn.execute(stmt)


def seed(engine: sa.Engine) -> dict[str, Any]:
    """Create or reuse the demo tenant and its four role users."""
    tenant_id = _existing_tenant_id(engine, DEMO_TENANT_SLUG)
    if tenant_id is None:
        tenant_id = provision_tenant(engine, name=DEMO_TENANT_NAME, slug=DEMO_TENANT_SLUG)

    user_ids: dict[str, str] = {}
    for role, email in DEMO_USERS:
        user_id = _ensure_user(engine, email)
        user_ids[role.value] = user_id
        _ensure_membership(engine, tenant_id, user_id, role)
    return {"tenant_id": tenant_id, "user_ids": user_ids}


def _print_report(result: Mapping[str, Any]) -> None:
    tenant_id = str(result["tenant_id"])
    user_ids = result["user_ids"]
    assert isinstance(user_ids, dict)
    print(f"DEMO_TENANT_SLUG={DEMO_TENANT_SLUG}")
    print(f"DEMO_TENANT_ID={tenant_id}")
    for role, _email in DEMO_USERS:
        print(f"USER[{role.value}]={user_ids[role.value]}")
    print("")
    print(f"{TOKEN_BINDING_ENV} format (replace <TOKEN> with a secret; one entry per token/user):")
    print('  {"<TOKEN>": {"tenant_id": "<TENANT_ID>", "user_id": "<USER_ID>"}}')
    print("The token is never generated or printed by this script.")


def main() -> int:
    try:
        url = _database_url()
        engine = sa.create_engine(normalize_database_url(url))
    except SeedError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception:
        print(
            "ERROR: ADR_DATABASE_URL is not a usable PostgreSQL URL; no URL or secrets were printed.",
            file=sys.stderr,
        )
        return 2

    try:
        result = seed(engine)
    except Exception:
        print(
            "ERROR: seed failed; check the database URL, migrations 0003-0006c, and write grants. No URL or secrets were printed.",
            file=sys.stderr,
        )
        return 1
    finally:
        engine.dispose()

    _print_report(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
