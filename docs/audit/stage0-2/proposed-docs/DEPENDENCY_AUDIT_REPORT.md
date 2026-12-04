# Dependency Audit Report (proposed new file, NOT APPLIED)

Source: Stage 0 `stage-0-dependency-audit.md` (183 locked packages) and Stage 0.2 `07-chromadb-removal-impact-analysis.md`. Box copy, not laptop, 2026-12-04. No dependency or lock file was changed.

## Summary
- `uv.lock`: 183 packages. Vulnerability data: OSV batch query (free, read-only).
- **chromadb 1.5.9** (optional `memory` extra): GHSA-f4j7-r4q5-qw2c (CRITICAL), GHSA-36p7-vc44-83pf (CRITICAL), GHSA-2wm9-hf6c-p5cr (HIGH), GHSA-xph7-9rjv-w5fr (HIGH). No fixed version (`last_affected` 1.5.9). Owner rule: no chromadb. D-03: removal planning only.
- chromadb closure: 86 packages. **29 leave the lock graph** with chromadb (chromadb + 28 transitive): VERIFIED statically; final after an approved re-lock. **57 stay** (needed by core or other extras).
- Pinned constraint kept: `av>=12.0,<16`.
- CI dependency audit does not cover extras (S-11).

## Removal readiness
Gates: laptop backup verified → owner approval → baseline parity capture → `pyproject.toml` edit + `uv lock` → lock-diff review (exactly 29 removed) → parity/regression tests → data-preservation checksums. Rollback: restore `pyproject.toml`/`uv.lock` and re-sync (re-introduces the advisories).
