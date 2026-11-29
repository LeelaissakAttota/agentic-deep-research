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
| Physical/WAL PITR (**opt-in helper; live replay verified on a disposable PostgreSQL 16 instance, full cluster remains operator-run**) | `persistence/pitr.py` → `pg_basebackup` argv, WAL `archive_command`, recovery settings | Whole cluster replayed to a chosen timestamp | Operator-run point-in-time recovery only |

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

Four distinct levels are recorded; they are **not** interchangeable.

1. **Unit tests** — `tests/unit/test_backup_recovery.py`: production guard,
   credential-free argv/results, bounded execution, POSIX path rendering for
   container exec, fail-closed schema mismatch, and a fake-repository logical
   backup → restore → state-comparison round-trip.
2. **Disposable single-database logical round-trip (2026-11-22)** — one PG16
   container, two databases (`adr_test` → `adr_restore`), application-level
   `backup_sessions`/`restore_sessions` JSONL. Result: seeded 2, exported 2,
   restored 2, state matched, schema mismatch rejected. This was **not** a
   cross-instance restore.
3. **Cross-instance logical restore with real PostgreSQL utilities
   (2026-11-22, EXECUTED)** — two independent `pgvector/pgvector:0.8.7-pg16`
   containers on a temporary private network, each with its own container ID,
   anonymous data volume, port and randomly generated credentials. Source
   container `adr-restore-source-457b3adc`
   (`af6ec605a362…`), destination `adr-restore-destination-457b3adc`
   (`debff4fcecb…`), both PostgreSQL **16.15**. Two application sessions with
   nested JSON metadata and typed agent messages were seeded via
   `ResearchSessionRepository`. `BackupPlan` + `run_dump` executed real
   `pg_dump --format=custom` inside the source container; `run_restore` executed
   real `pg_restore --clean --if-exists` inside the destination container.
   Results: dump exit 0, restore exit 0, backup **3,977 bytes**,
   SHA-256 `210f0a89c40c38745baef6d81620aa934f9a331793ddb7b0b6e6650b7dd996d4`.
   Row counts: source 2 / destination 2; `schema_metadata` version 1 on both;
   all session IDs and full `ResearchSessionSnapshot` payloads matched; every
   restored payload parsed through the application model. Negative tests:
   incompatible schema version rejected; a corrupted archive restored into a
   third throwaway database was rejected (exit 1, "not a valid archive"); source
   and restored destination were unchanged afterwards. Temporary containers,
   volumes and network were removed; `adr-test-postgres` remained healthy.
   Evidence: `internal-docs/backup-restore-evidence/`.
4. **Physical / WAL / point-in-time recovery — disposable replay validated, full cluster remains operator-run.** A
   custom-format `pg_dump`/`pg_restore` into a separate instance is a logical
   restore, not physical-cluster recovery or PITR. An opt-in helper module and
   offline unit tests exist (below), and a live WAL replay on a disposable
   PostgreSQL 16 instance reached the chosen target and recovered only the
   pre-target row (`internal-docs/OWNER_DECISIONS_TELUGU_2026-11-25.md`).
   Production replay remains an **operator step**.

A cross-platform fix was required: `build_dump_command` and
`build_restore_command` now render file paths with `.as_posix()` so a Windows
host can pass POSIX paths to `pg_dump`/`pg_restore` inside a container. The
final validation ran without any harness path workaround.

## Physical / WAL / point-in-time recovery helper (opt-in, offline-only validation)

`src/deep_research/persistence/pitr.py` is an **opt-in** helper for operators who
run their own PostgreSQL cluster and want a documented WAL-archiving/PITR path.
It does not connect to a database at import time and changes nothing about the
logical backup procedure above.

| Function | Purpose |
| --- | --- |
| `PitrPlan` | Validated target: PostgreSQL URL, absolute/bounded/shell-safe `archive_dir` and `data_dir`, optional timezone-aware `recovery_target_time`, timeout, optional `command_prefix` |
| `wal_archive_command(plan)` | Renders the PostgreSQL `archive_command` value (`test ! -f '<archive>/%f' && cp '%p' '<archive>/%f'`), with no credentials or shell metacharacters |
| `build_basebackup_command(plan)` | Shell-free `pg_basebackup --format=plain --wal-method=stream --no-password ...` argv with POSIX paths (works with a `docker exec` prefix) |
| `recovery_settings` / `render_recovery_config` | `restore_command`, canonical `recovery_target_time`, `recovery_target_action=promote`, `recovery_target_timeline=latest` as PostgreSQL config lines |
| `write_recovery_files(plan, base_dir=..., overwrite=False)` | Writes `postgresql.auto.conf` and `recovery.signal` into an already-prepared, stopped data directory; refuses to overwrite by default |
| `run_basebackup` / `run_pitr_sequence` | Bounded execution with an injectable runner, returning only `returncode` and `command` (never a URL, path or password) |

Fail-closed guards: loopback target unless `allow_nonlocal=True`; **every**
restore/preparation helper requires `acknowledge_destructive=True` (generating
an `archive_command` does not); absolute, bounded, shell-safe paths; distinct
archive/data directories; timezone-aware ISO-8601 recovery time; no password in
argv, generated config, child environment passed to callers, results or logs
(the password is set only as `PGPASSWORD` in the child process).

Operator procedure (documented for a disposable instance; **not executed here**):

```bash
# 1. Enable continuous archiving on the SOURCE server (operator config, no secrets in argv):
#    wal_level = replica
#    archive_mode = on
#    archive_command = <output of wal_archive_command(plan)>
# 2. Take a base backup into a separate data directory:
python -c "from deep_research.persistence.pitr import ...; print(build_basebackup_command(plan))"
# 3. Stop the target server, write recovery.signal + postgresql.auto.conf:
python -c "from deep_research.persistence.pitr import ...; print(write_recovery_files(plan, base_dir=Path('/prepared/pgdata')))"
# 4. Start PostgreSQL on the prepared directory; it replays WAL to the target
#    time and promotes. Verify row counts/session payloads before use.
```

**Validated here:** `tests/unit/test_pitr_backup.py` (9 tests, mocks/`tmp_path`
only) covers the production/non-loopback guard, acknowledgement guard, path and
time validation, credential-free POSIX argv and config, bounded sanitized
execution, and the recovery-file write/no-overwrite behaviour. `ruff check` and
`mypy --strict` pass on the module.

**Validated separately:** on a disposable PostgreSQL 16 instance a live WAL
replay reached the chosen target and recovered only the pre-target row
(`internal-docs/OWNER_DECISIONS_TELUGU_2026-11-25.md`). The offline tests below
do not take a base backup, archive WAL in-process, stop/start a server, or prove
production disaster recovery; the helper is a safe, credential-free way to
*build* the operator commands. The pre-existing `adr-test-postgres` container
was not modified or deleted.

- This test proves cross-instance **logical** restore of `research_sessions`
  and `schema_metadata`. It does not prove physical WAL restore, PITR, or
  production disaster recovery.
- Auxiliary hashed schemas, RAG/vector data and MinIO artifacts were not seeded
  or compared; they are outside the tested scope.
- `copy`/`import` upsert by session id and never delete rows; restoring into a
  database that still holds old rows may leave stale rows. Reset the disposable
  target first.
- The PITR helper is opt-in and offline-tested only; see the section above for
  the explicit list of what is not validated.
- Backups can contain research content; store them with the same care as the
  database itself and never commit them (the `data/` tree is gitignored).
