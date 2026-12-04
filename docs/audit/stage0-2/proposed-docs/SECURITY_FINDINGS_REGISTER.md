# Security Findings Register (proposed new file, NOT APPLIED)

Source: Stage 0 / 0.2 audit, box copy, not laptop (2026-12-04). Detail and line evidence: `05-security-blocker-evidence.md`, `07-chromadb-removal-impact-analysis.md`. No tests were executed.

| ID | Severity | Title | Status | Class | Owner phase |
|---|---|---|---|---|---|
| F-01 | HIGH | Runtime/CI connect as superuser `adr`, bypassing RLS | OPEN | VERIFIED config/code; runtime NOT VERIFIED | P0-2 (D1) |
| S-07 | HIGH (cond.) | RAG `auto` falls back to an untenanted local index under a tenant context | OPEN | VERIFIED code | P0-2 (D2) |
| F-03 | CRITICAL | RBAC helpers have 0 production callers | OPEN | VERIFIED | P0-4 |
| F-04 | CRITICAL | Resume ownership; remediated in code, independent review pending | REVIEW PENDING | VERIFIED code / review BLOCKED | P0-1 |
| F-05 | HIGH | Audit logging not wired into request paths | OPEN | VERIFIED | P0-5 (U-3) |
| F-09 | MEDIUM | Two competing generic-403 handlers (wt vs p0-3) | OPEN, owner choice | VERIFIED | P0-3 (D7/D8) |
| S-08 | LOW | Long-term memory store has no tenant field | OPEN (documented) | VERIFIED | later design |
| S-09 | LOW | Self-asserted `X-Operator` header | OPEN | VERIFIED | P0-5 |
| S-11 | MEDIUM | CI dependency audit ignores optional extras | OPEN | VERIFIED | CI decision |
| S-12 | MEDIUM | A test uses SQLite (owner rule: PostgreSQL only) | OPEN | VERIFIED | separate task |
| S-13 | MEDIUM | `adr_app` lacks SELECT on `alembic_version`/`schema_metadata` | OPEN | VERIFIED code / effect NOT VERIFIED | P0-2 |
| CH-01 | HIGH | chromadb 1.5.9: 2 CRITICAL + 2 HIGH advisories, no fix | OPEN, planning (D-03) | VERIFIED (OSV) | D-03 |
| CH-05 | MEDIUM | stale `research_memory.json` would be auto-loaded after chromadb removal | OPEN | VERIFIED (stat) | D-03 |
