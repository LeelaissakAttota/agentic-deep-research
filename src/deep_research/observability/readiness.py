"""P7-06: sanitized dependency readiness snapshot for operational checks.

Reports only boolean dependency state and bounded diagnostic codes — no URLs,
credentials, tokens, user content or exception text. Pure and offline.
"""

from __future__ import annotations

import os
from typing import Any

SCHEMA_VERSION = "1.0"
TASK_ID = "P7-06"


def readiness_snapshot() -> dict[str, Any]:
    """Return a credential-free readiness snapshot of process dependencies."""
    token_configured = len(os.environ.get("DEEP_RESEARCH_CONTROL_TOKEN", "")) >= 16
    database_configured = bool(os.environ.get("ADR_DATABASE_URL", "").strip())
    checks = [
        {"name": "control_token", "ready": token_configured,
         "detail": "configured" if token_configured else "unconfigured"},
        {"name": "postgres_url", "ready": database_configured,
         "detail": "configured" if database_configured else "unconfigured"},
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "ready": all(check["ready"] for check in checks),
        "checks": checks,
    }
