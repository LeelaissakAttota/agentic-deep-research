"""Scoped bearer tokens for the research and control APIs (P7-05).

Backward compatible: ``DEEP_RESEARCH_CONTROL_TOKEN`` remains the single shared
admin token with full scope (byte-identical comparison via ``hmac.compare_digest``
and the same 16-character minimum). Optionally, ``DEEP_RESEARCH_API_TOKENS`` is a
JSON object mapping a token string to a list of scopes. Supported scopes are
``research:submit``, ``research:read`` and ``control:admin``.

Tokens are secrets: they are compared in constant time and never logged, echoed
in errors, or included in a snapshot. A token with no valid scopes is recognized
but denied with HTTP 403 (missing/unknown scope), not treated as absent.
"""

from __future__ import annotations

import hmac
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

MIN_TOKEN_CHARS: Final = 16
CONTROL_TOKEN_ENV: Final = "DEEP_RESEARCH_CONTROL_TOKEN"
SCOPED_TOKENS_ENV: Final = "DEEP_RESEARCH_API_TOKENS"
# Optional F7 mapping: token -> {"tenant_id": ..., "user_id": ...}. It is never
# inferred from a client-supplied header and is validated against membership.
TENANT_IDENTITIES_ENV: Final = "DEEP_RESEARCH_API_TOKEN_TENANTS"

SCOPE_SUBMIT: Final = "research:submit"
SCOPE_READ: Final = "research:read"
SCOPE_ADMIN: Final = "control:admin"
ALL_SCOPES: Final = frozenset({SCOPE_SUBMIT, SCOPE_READ, SCOPE_ADMIN})

AUTH_DETAIL: Final = "invalid or missing bearer token"
FORBIDDEN_DETAIL: Final = "token is missing the required scope"
UNCONFIGURED_DETAIL: Final = "bearer token is not configured"


@dataclass(frozen=True)
class TenantIdentity:
    """Authenticated tenant/user binding for a bearer token (F7).

    Both values come from server-side configuration, never from request headers.
    ``user_id`` is required for membership validation; a token bound to a tenant
    but with no user is denied rather than granted implicit access.
    """

    tenant_id: str
    user_id: str | None = None


@dataclass(frozen=True)
class Authorized:
    """Successful authorization; scopes are exposed for auditing only (never logged)."""

    scopes: frozenset[str]
    tenant: TenantIdentity | None = None


@dataclass(frozen=True)
class AuthFailure:
    """An HTTP authorization failure with a safe, secret-free detail."""

    status_code: int
    detail: str


def parse_scoped_tokens(raw: str | None) -> dict[str, frozenset[str]]:
    """Parse the optional JSON token->scopes mapping, ignoring malformed entries.

    A token shorter than 16 characters or a non-list scope value is dropped.
    Unknown scope names are filtered out; a syntactically valid token whose
    scopes are all unknown is kept with an empty set so it yields 403, not 401.
    """
    if not raw or not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    out: dict[str, frozenset[str]] = {}
    for token, scopes in payload.items():
        if not isinstance(token, str) or len(token) < MIN_TOKEN_CHARS:
            continue
        if not isinstance(scopes, list):
            continue
        clean = frozenset(s for s in scopes if isinstance(s, str) and s in ALL_SCOPES)
        out[token] = clean
    return out


def _bearer_token(authorization: str | None) -> str | None:
    """Extract the bearer token, preserving the legacy case-sensitive prefix."""
    if not authorization or not authorization.startswith("Bearer "):
        return None
    supplied = authorization[len("Bearer ") :].strip()
    return supplied or None


def parse_tenant_identities(raw: str | None) -> dict[str, TenantIdentity]:
    """Parse ``DEEP_RESEARCH_API_TOKEN_TENANTS`` safely.

    Expected shape::

        {"token-with-16-chars": {"tenant_id": "t1", "user_id": "u1"}}

    Malformed entries are ignored. A token bound to a tenant but without a
    user is still kept (tenant-only) so the caller can deny it explicitly
    instead of silently falling back to self-hosted mode.
    """
    if not raw or not raw.strip():
        return {}
    try:
        payload = json.loads(raw)
    except (ValueError, TypeError):
        return {}
    if not isinstance(payload, dict):
        return {}
    out: dict[str, TenantIdentity] = {}
    for token, value in payload.items():
        if not isinstance(token, str) or len(token) < MIN_TOKEN_CHARS:
            continue
        if isinstance(value, dict):
            tid = value.get("tenant_id")
            uid = value.get("user_id")
        elif isinstance(value, str):
            tid, uid = value, None
        else:
            continue
        if not isinstance(tid, str) or not tid.strip():
            continue
        out[token] = TenantIdentity(tenant_id=tid.strip(), user_id=uid.strip() if isinstance(uid, str) else None)
    return out


@dataclass(frozen=True)
class TokenRegistry:
    """Per-request snapshot of configured tokens (never stored or logged)."""

    single: str
    scoped: Mapping[str, frozenset[str]]
    tenants: Mapping[str, TenantIdentity]

    @property
    def configured(self) -> bool:
        return len(self.single) >= MIN_TOKEN_CHARS or bool(self.scoped)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> TokenRegistry:
        env = environ if environ is not None else os.environ
        return cls(
            single=env.get(CONTROL_TOKEN_ENV, ""),
            scoped=parse_scoped_tokens(env.get(SCOPED_TOKENS_ENV)),
            tenants=parse_tenant_identities(env.get(TENANT_IDENTITIES_ENV)),
        )


def authorize(
    authorization: str | None,
    required_scope: str,
    *,
    registry: TokenRegistry | None = None,
    single_token: str | None = None,
) -> Authorized | AuthFailure:
    """Authorize one bearer header for ``required_scope``.

    ``single_token`` overrides the environment's single admin token (used by the
    control API, which receives it explicitly). Returns :class:`Authorized` on
    success, otherwise an :class:`AuthFailure` carrying a safe HTTP status:

    * 503 - no token is configured (fail closed, research API contract)
    * 401 - missing, malformed or unknown token
    * 403 - recognized scoped token without the required scope
    """
    reg = registry if registry is not None else TokenRegistry.from_env()
    single = single_token if single_token is not None else reg.single
    if not (len(single) >= MIN_TOKEN_CHARS or bool(reg.scoped)):
        return AuthFailure(503, UNCONFIGURED_DETAIL)
    supplied = _bearer_token(authorization)
    if supplied is not None:
        if len(single) >= MIN_TOKEN_CHARS and hmac.compare_digest(supplied.encode(), single.encode()):
            # Legacy caller: full admin scope, no tenant binding. Self-hosted
            # deployments keep their existing single-tenant behaviour.
            return Authorized(ALL_SCOPES)
        for token, scopes in reg.scoped.items():
            if hmac.compare_digest(supplied.encode(), token.encode()):
                if required_scope in scopes:
                    return Authorized(scopes, tenant=reg.tenants.get(token))
                return AuthFailure(403, FORBIDDEN_DETAIL)
    return AuthFailure(401, AUTH_DETAIL)
