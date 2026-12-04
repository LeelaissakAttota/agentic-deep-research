"""Tenant models (F7)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum

import sqlalchemy as sa

tenancy_metadata = sa.MetaData()

tenants = sa.Table(
    "adr_tenants",
    tenancy_metadata,
    sa.Column("tenant_id", sa.String(36), primary_key=True),
    sa.Column("name", sa.String(200), nullable=False),
    sa.Column("slug", sa.String(100), nullable=False, unique=True),
    sa.Column("status", sa.String(32), nullable=False, default="active"),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)

users = sa.Table(
    "adr_users",
    tenancy_metadata,
    sa.Column("user_id", sa.String(36), primary_key=True),
    sa.Column("email", sa.String(320), nullable=False, unique=True),
    sa.Column("display_name", sa.String(200), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)

memberships = sa.Table(
    "adr_memberships",
    tenancy_metadata,
    sa.Column("membership_id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(36), sa.ForeignKey("adr_tenants.tenant_id", ondelete="CASCADE"), nullable=False),
    sa.Column("user_id", sa.String(36), sa.ForeignKey("adr_users.user_id", ondelete="CASCADE"), nullable=False),
    sa.Column("role", sa.String(32), nullable=False),
    sa.Column("status", sa.String(32), nullable=False, default="active"),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    sa.UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
)

audit_logs = sa.Table(
    "adr_audit_logs",
    tenancy_metadata,
    sa.Column("audit_id", sa.String(36), primary_key=True),
    sa.Column("tenant_id", sa.String(36), nullable=True),
    sa.Column("actor_user_id", sa.String(36), nullable=True),
    sa.Column("action", sa.String(128), nullable=False),
    sa.Column("resource_type", sa.String(64), nullable=True),
    sa.Column("resource_id", sa.String(128), nullable=True),
    sa.Column("outcome", sa.String(32), nullable=False),
    sa.Column("metadata", sa.Text, nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
)

sa.Index("ix_adr_memberships_tenant", memberships.c.tenant_id)
sa.Index("ix_adr_audit_logs_tenant_created", audit_logs.c.tenant_id, audit_logs.c.created_at.desc())


class Role(str, Enum):
    OWNER = "owner"
    ADMIN = "admin"
    RESEARCHER = "researcher"
    VIEWER = "viewer"


ROLE_RANK = {Role.OWNER: 4, Role.ADMIN: 3, Role.RESEARCHER: 2, Role.VIEWER: 1}


def new_id() -> str:
    return str(uuid.uuid4())


def now_utc() -> datetime:
    return datetime.now(timezone.utc)
