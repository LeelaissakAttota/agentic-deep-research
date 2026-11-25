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

## 2026-11-25 update — live WAL/PITR validation (supersedes the limitation above)

Owner direction: validate the operator step on disposable infrastructure. A real
point-in-time recovery was executed between two throwaway PostgreSQL 16 containers;
no production database was touched.

| Check | Result |
| --- | --- |
| Source instance WAL mode | `wal_level=replica`, `archive_mode=on`, `archive_command` copying into a temporary archive |
| Base backup | `pg_basebackup` (plain format, streamed WAL) taken **before** the probe rows were inserted |
| Probe rows | `before-target` at `2026-11-24T20:56:37.835685+00`; `after-target` at `2026-11-24T20:56:45.614570+00` |
| Recovery target | `2026-11-24T20:56:41+00:00` (between the two rows) |
| Recovery settings | `restore_command`, `recovery_target_time`, `recovery_target_action=promote`, `recovery_target_timeline=latest` |
| Recovered rows | **1 row** — only `before-target`; PostgreSQL logged `recovery stopping before commit of transaction 749, time 2026-11-24 20:56:45.615415+00` |
| Verdict | **PITR VERIFIED on a disposable PostgreSQL 16 instance** |

The `src/deep_research/persistence/pitr.py` helper builds the same argv/configuration
without placing credentials in argv or logs; the live run used the same settings.
Both temporary containers were removed afterwards.

## 2026-11-25 — full-cluster physical restore: explanation and recommendation

A helpful analogy: a **logical restore** is copying the important pages out of a
ledger into a fresh notebook (what `pg_dump`/`pg_restore` already proved here).
**PITR** is taking a snapshot of the notebook and replaying the daily journal up
to an exact minute (now proved on a disposable PostgreSQL 16 pair). A **full-cluster
physical restore** is rebuilding the entire bank branch from a disk image: the
notebooks, the staff accounts, the filing cabinets, the safe settings and the
journal all come back together. It needs a matching PostgreSQL major version, a
stopped target, a copied data directory and an operator who owns the outage.

**Recommendation for this project:** do **not** chase a live full-cluster restore.
The product's own backup boundary is per-session logical data; that boundary plus
PITR is verified and documented. Full-cluster physical restore is infrastructure
recovery owned by whoever runs the PostgreSQL host, and no deployment is planned
(public deployment was cancelled). Keep it as a clearly labelled operator
procedure, revisit only if a hosted deployment with real operational data appears.

