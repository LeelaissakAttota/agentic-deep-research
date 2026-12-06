"""Step 6: the one-command demo path, end to end on a real PostgreSQL (+ pgvector) schema.

Offline research (no network, no model keys) with the demo RAG flags: Alembic-migrated
schema, session persisted in PostgreSQL, report indexed into the tenant's pgvector pool,
and the second run receiving the first as advisory prior work through hybrid + KG
retrieval. Nothing here calls an external service.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

sa = pytest.importorskip("sqlalchemy")

from deep_research.api.research_service import ResearchApplication, ResearchSubmission  # noqa: E402
from deep_research.core.config import Settings  # noqa: E402
from deep_research.rag.pg_store import PgVectorStore  # noqa: E402
from deep_research.tenancy.context import TenantContext, reset_tenant_context, set_tenant_context  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TENANT = "tenant-demo"
DEMO_FLAGS = {
    "ADR_RAG_ENABLED": "true", "ADR_RAG_RESEARCH_CONTEXT": "true", "ADR_RAG_AUTO_INDEX": "true",
    "ADR_RAG_EMBEDDINGS": "hashing", "ADR_RAG_INDEX": "pgvector", "ADR_RAG_KG": "true",
}


def _migrated_url(pg_test_url: str, schema: str) -> str:
    from alembic import command
    from alembic.config import Config

    separator = "&" if "?" in pg_test_url else "?"
    url = f"{pg_test_url}{separator}options=-csearch_path%3D{schema}"
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "alembic"))
    prev = os.environ.get("ADR_DATABASE_URL")
    os.environ["ADR_DATABASE_URL"] = url
    try:
        command.upgrade(cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("ADR_DATABASE_URL", None)
        else:
            os.environ["ADR_DATABASE_URL"] = prev
    return url


@contextmanager
def _tenant(tenant_id: str) -> Iterator[None]:
    token = set_tenant_context(TenantContext(tenant_id=tenant_id, user_id="demo-user"))
    try:
        yield
    finally:
        reset_tenant_context(token)


def test_offline_demo_run_persists_indexes_and_reuses_prior_work(
        pg_schema, pg_test_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    engine, schema = pg_schema
    url = _migrated_url(pg_test_url, schema)
    if not PgVectorStore.available(engine) or not PgVectorStore.table_exists(engine):
        pytest.skip("pgvector not available in this test database")
    monkeypatch.setenv("ADR_DATABASE_URL", url)
    for name, value in DEMO_FLAGS.items():
        monkeypatch.setenv(name, value)

    app = ResearchApplication(Settings(_env_file=None))
    assert app.settings.research_mode == "offline"

    async def run() -> tuple[object, object]:
        with _tenant(TENANT):
            first = await app.submit(ResearchSubmission(objective="solar battery storage reliability"))
            second = await app.submit(ResearchSubmission(objective="solar battery storage reliability and cost"))
        return first, second

    first, second = asyncio.run(run())
    assert first.status == "completed" and second.status == "completed"  # type: ignore[attr-defined]

    with engine.connect() as conn:
        sessions = conn.execute(sa.text(
            "SELECT count(*) FROM research_sessions WHERE tenant_id = :t"), {"t": TENANT}).scalar()
        chunks = conn.execute(sa.text(
            "SELECT count(*) FROM adr_rag_doc_chunks WHERE tenant_id = :t"), {"t": TENANT}).scalar()
        foreign = conn.execute(sa.text(
            "SELECT count(*) FROM adr_rag_doc_chunks WHERE tenant_id IS DISTINCT FROM :t"), {"t": TENANT}).scalar()
    assert sessions == 2  # both runs checkpointed in PostgreSQL under the tenant
    assert chunks > 0 and foreign == 0  # reports indexed into the tenant's pgvector pool only

    report = second.report or {}  # type: ignore[attr-defined]
    assert "rag_context_error" not in report, report.get("rag_context_error")
    context = report.get("rag_context")
    assert isinstance(context, dict) and context["kg"] is True and context["advisory_hits"] >= 1
    assert "KG" in str(context["retrieval"])
    # Offline runs make no model calls, so there is no token ledger and no paid cost.
    assert "token_usage" not in report
