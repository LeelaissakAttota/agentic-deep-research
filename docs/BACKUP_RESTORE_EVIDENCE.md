# Backup & Restore Evidence (published, sanitized)

This is the **public, sanitized** summary of the backup/restore validation
executed on 2026-11-22. The raw evidence files (including a binary dump and a
JSON file that contained a local temporary path) remain local-only under
`internal-docs/backup-restore-evidence/`; the personal path has been removed
from this published version.

## What was validated

A real logical round-trip using `pg_dump` / `pg_restore` between **two disposable
PostgreSQL 16.15 containers**:

| Check | Result |
| --- | --- |
| Sessions seeded into source instance | 2 |
| Sessions exported by `pg_dump` | 2 |
| Sessions restored into target instance | 2 |
| Session IDs match | Yes |
| Session payloads match | Yes |
| Dump size | 3,977 bytes |
| Schema-mismatch rejection | PASSED (restore rejected) |
| Corrupt-archive rejection | PASSED (restore rejected) |

Both containers were removed afterwards; no production database was touched.

## Implementation

- `src/deep_research/persistence/backup.py` provides production-guard checks,
  credential-free argv (no passwords on the command line), and a fail-closed
  schema check before restore.
- `tests/unit/test_backup_recovery.py` covers the guarded behavior, including a
  regression test that the `pg_dump`/`pg_restore` argv uses POSIX paths for
  container execution on Windows (`path.as_posix()`).

## Limitation (explicit)

Only **logical** backup/restore is validated. Physical / WAL / point-in-time
recovery (PITR) and full-cluster restore are **not** validated and must not be
claimed as verified capabilities.
