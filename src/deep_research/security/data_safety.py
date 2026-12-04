"""Deterministic detection of secret-like fields and credential-bearing metadata.

The detector is deliberately shared by the API boundary (``ResearchSubmission``)
and the persistence boundary (``serialize_snapshot``). It only ever returns a
*location* -- never the value that triggered detection -- so callers can build
safe error messages and logs.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import parse_qsl, urlsplit

# Exact, normalized key names that are always treated as credential-bearing.
_SECRET_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "bearer",
        "client_secret",
        "cookie",
        "credential",
        "credentials",
        "encryption_key",
        "id_token",
        "passphrase",
        "password",
        "private_key",
        "refresh_token",
        "secret",
        "secret_key",
        "session_token",
        "set_cookie",
        "signing_key",
        "token",
    }
)
# Suffixes cover names such as ``auth_token``, ``provider_api_key``,
# ``db_password`` and ``service_credential`` without flagging legitimate keys
# such as ``public_key``, ``sort_key`` or ``cache_key``.
_SECRET_SUFFIXES = (
    "_api_key",
    "_credential",
    "_passphrase",
    "_password",
    "_secret",
    "_token",
)

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

# Names of URL query parameters that carry credentials. This deliberately uses
# the same matching rule as mapping keys (exact key or sensitive suffix).
_SENSITIVE_NAME_PATTERN = (
    r"(?:api[_-]?key|access[_-]?token|refresh[_-]?token|session[_-]?token|"
    r"id[_-]?token|client[_-]?secret|pass(?:word|phrase)|secret|token|"
    r"authorization|credential(?:s)?)"
)

# Credential-shaped text found in otherwise free-form metadata values.
_CREDENTIAL_PATTERNS = tuple(
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        # Authorization: Bearer <value> / Basic <value> / Token <value>
        r"\bauthorization\s*:\s*(?:bearer|basic|token|digest)\s+\S+",
        # A bare bearer token in prose.
        r"\bbearer\s+[A-Za-z0-9\-._~+/=]{8,}",
        # Sensitive URL query parameters (no spaces in real query syntax).
        # A generic ``key=value`` rule in prose would reject legitimate text
        # such as an objective quoting an example credential for redaction.
        r"[?&]" + _SENSITIVE_NAME_PATTERN + r"=",
        # PEM-encoded private keys.
        r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY-----",
        # Provider-issued token formats.
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"\bgh[pousr]_[A-Za-z0-9]{20,}\b",
        r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b",
        # JSON Web Tokens: header.payload.signature.
        r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\b",
    )
)


def _normalize_key(raw_key: Any) -> str:
    """Normalize a key for comparison (camelCase, dashes and spaces included)."""
    text = _CAMEL_BOUNDARY.sub("_", str(raw_key).strip())
    return text.lower().replace("-", "_").replace(" ", "_")


def _is_sensitive_key(raw_key: Any) -> bool:
    key = _normalize_key(raw_key)
    return key in _SECRET_KEYS or key.endswith(_SECRET_SUFFIXES)


def _query_has_sensitive_param(query: str) -> bool:
    if not query:
        return False
    try:
        params = parse_qsl(query, keep_blank_values=True)
    except ValueError:
        return False
    return any(_is_sensitive_key(name) for name, _ in params)


def _string_contains_credentials(value: str) -> bool:
    if any(pattern.search(value) for pattern in _CREDENTIAL_PATTERNS):
        return True
    # Only parse whole-string URLs. Parsing prose that merely contains a URL
    # would treat everything after its first '?' as query parameters and flag
    # legitimate report/objective text.
    if value.startswith(("http://", "https://", "//")):
        try:
            parsed = urlsplit(value)
        except ValueError:
            return False
        if parsed.username is not None or parsed.password is not None:
            return True
        if _query_has_sensitive_param(parsed.query):
            return True
        if _query_has_sensitive_param(parsed.fragment):
            return True
    return False


def _path_key(raw_key: Any) -> str:
    """Return a key usable in a diagnostic path, redacting credential-like keys."""
    text = str(raw_key)
    if _string_contains_credentials(text):
        return "<redacted-key>"
    return text


def find_sensitive_data_path(value: Any, path: str = "data") -> str | None:
    """Return the first secret-like location without returning its value."""
    if isinstance(value, Mapping):
        return _find_mapping_path(value, path)
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return _find_sequence_path(value, path)
    if isinstance(value, str) and _string_contains_credentials(value):
        return path
    return None


def _find_mapping_path(value: Mapping[Any, Any], path: str) -> str | None:
    for raw_key, nested_value in value.items():
        safe_key = _path_key(raw_key)
        nested_path = f"{path}.{safe_key}"
        # A credential embedded in the key itself must never be echoed in a
        # diagnostic path, so report the redacted location instead.
        if safe_key != str(raw_key) or _is_sensitive_key(raw_key):
            return nested_path
        found = find_sensitive_data_path(nested_value, nested_path)
        if found is not None:
            return found
    return None


def _find_sequence_path(value: Sequence[Any], path: str) -> str | None:
    for index, nested_value in enumerate(value):
        found = find_sensitive_data_path(nested_value, f"{path}[{index}]")
        if found is not None:
            return found
    return None
