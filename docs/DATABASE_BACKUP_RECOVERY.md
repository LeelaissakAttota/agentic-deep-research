# P7-04 — PostgreSQL Backup & Recovery Procedure

Scope: research-session state stored in PostgreSQL (the mandatory backend).
Backups and restores are **explicit, loopback-guarded operations** implemented
in `src/deep_research/persistence/backup.py`. No production database is touched
by tests or by this procedure.

## Two layers

| Layer | Mechanism | Covers | Used for |
| --- | --- | --- | --- |
| Logical (verified automatically) | `backup_sessions` / `restore_sessions` → versioned JSONL via `deep-research-migrate` | `research_sessions` aggregate (state, plans, sources, evidence, claims, report metadata) | Disposable-DB round-trip and state comparison |
| Physical (operator procedure) | `pg_dump --format=custom` / `pg_restore --clean --if-exists` | Whole cluster, including auxiliary hashed schemas | Full disaster recovery |

The logical layer reuses `ResearchSessionSnapshot.model_validate_json`, so a
snapshot with an incompatible `schema_version` is rejected fail-closed. The
physical layer uses shell-free argv; the password is supplied only through
`PGPASSWORD` in the child process environment and never appears in a command,
result, report or log. `BackupPlan` rejects any non-loopback target unless
`allow_nonlocal=True` is set explicitly for an authorised production backup.

## Procedure (local / disposable environment)

```bash
# 0. Use a DISPOSABLE database only. Locally generated password, never committed.
$env:ADR_TEST_DATABASE_URL='postgresql://adr:<local-value>@127.0.0.1:15433/adr_test'
$env:ADR_DATABASE_URL=$env:ADR_TEST_DATABASE_URL

# 1. Logical backup (application-level, versioned).
python -c "from deep_research.persistence.factory import open_repository; from deep_research.persistence.backup import backup_sessions; from pathlib import Path; print(backup_sessions(open_repository(), Path('data/backups/sessions.jsonl')))"

# 2. Simulate loss: drop/reset the disposable database, recreate it, then restore.
#    (Only ever do this against a disposable target.)

# 3. Fail-closed logical restore (schema mismatch aborts).
python -c "from deep_research.persistence.factory import open_repository; from deep_research.persistence.backup import restore_sessions; from pathlib import Path; print(restore_sessions(open_repository(), Path('data/backups/sessions.jsonl')))"

# 4. Compare restored state to the pre-backup state (session count and payload).

# 5. Full-cluster physical backup/restore, using PG16 tools inside the container
#    to avoid client/server version skew. Commands are built by build_dump_command /
#    build_restore_command with command_prefix=('docker','exec','-e','PGPASSWORD',...).
```

## Verification evidence

- Offline unit coverage: `tests/unit/test_backup_recovery.py` — production guard,
  credential-free argv/results, bounded execution, fail-closed schema mismatch,
  and a logical backup → restore → state-comparison round-trip with a fake repo.
- Disposable PostgreSQL round-trip **EXECUTED 2026-11-22**: a fresh
  `pgvector/pgvector:0.8.7-pg16-bookworm` container was started on loopback port
  15433 with a locally generated, non-committed password, using container name
  `adr-p7-04-pg` (no existing container was touched). Two versioned sessions were
  seeded into database `adr_test`, exported with `backup_sessions`, and restored
  into a second disposable database `adr_restore` with `restore_sessions`.
  Result: `P7-04_LIVE_VALIDATION_PASSED seeded=2 exported=2 restored=2
  state_match=True schema_mismatch_rejected=True`. A `stored_schema_version=99`
  restore was rejected with `RestoreSchemaMismatch`. The container was removed
  afterwards. No production database was accessed.
- Full-cluster physical backup/restore against a disposable PG16 instance is an
  operator procedure documented above; the command builders are unit-tested,
  but no physical restore is claimed unless separately recorded.

## Limitations (do not overstate)

- The logical layer covers `research_sessions` only. Auxiliary hashed schemas,
  RAG/vector data and MinIO artifacts need the physical layer.
- `copy`/`import` upsert by session id and never delete rows; a restore into a
  database that still holds the old rows may leave stale sessions. Reset the
  disposable target first.
- Backups can contain research content; store them with the same care as the
  database itself and never commit them (the `data/` tree is gitignored).
