# A-11 F1–F6 Remediation + A-07 Final Verification Report

Date: 2026-12-02 · Branch: `adr-completion-integration` · Baseline: `e6d78cc`
Original independent review remains immutable at `docs/project/A11_A07_INDEPENDENT_ACCEPTANCE_REVIEW.md`.

## F1 — Transitive dependency bypass (FIXED)
- **Root cause:** production-only audit filtered findings by direct dependency names parsed from `pyproject.toml`.
- **Correction:** CI now generates the complete production closure from `uv.lock` via `uv export --frozen --no-dev --no-emit-project` into `requirements-prod.txt` (includes transitive packages), emits `production-closure.json`, runs `pip-audit -r requirements-prod.txt`, and the gate accepts `--production-closure`. Missing/empty closure fails closed; excluded non-production packages are reported (never silently dropped); unknown package names are not filtered silently.
- **Regression tests:** direct/transitive Critical and High block; dev-only excluded and reported; missing/empty provenance fails closed; urllib3 bypass reproduced then fixed (probe: blocking IDs now include `CVE-TRANSITIVE`).

## F2 — Null exception fields (FIXED)
- **Root cause:** `str(None)` produced `"None"` and passed non-empty checks.
- **Correction:** `_nonempty_str()` requires `isinstance(value, str)` and `.strip()`; applied to all 12 required exception fields.
- **Tests:** null/empty/whitespace/wrong-type owner, reviewer, evidence_ref rejected; valid named values accepted.

## F3 — Exception version matching (FIXED)
- **Root cause:** `affected_version` was required but never compared to finding version.
- **Correction:** `exception_matches()` compares package identity (case-insensitive), advisory identity (case-insensitive) and version via exact match or PEP 440 `SpecifierSet` (`packaging`); wildcards/prefixes rejected; parse errors fail closed; overlapping exceptions block.
- **Tests:** exact match, `>=1.0,<2.0` boundaries, prerelease rejection, ambiguous/wildcard rejection, package/advisory mismatch.

## F4 — Empty A-08 evidence (FIXED)
- **Root cause:** empty/missing evidence yielded all-zero PASS.
- **Correction:** `interpret_a08` requires `Results` non-empty, matching `ArtifactName` (expected assessed digest), `CreatedAt`, Trivy metadata, non-empty vulnerability records, and consistent counts; otherwise `GateError` (exit 2).
- **Tests:** real evidence yields 237 records / 105 advisories / 0 Critical / 53 High / 13 unique High / 0 fix / CVE-2026-124709 present / CVE-2026-85091 absent; empty, wrong-digest and incomplete structures rejected.

## F5 — Release audit integration (DOCUMENTED LIMITATION)
- **Ground truth:** the only workflow is `.github/workflows/quality.yml`; no release/publish workflow exists.
- **Correction:** `release-audit` relabeled as a **manual pre-flight check**, not an automatic mandatory release gate. Policy explicitly states automatic release enforcement is **NOT IMPLEMENTED** until a release workflow exists and calls the check. Manual dispatch retained. No release process invented.

## F6 — Duplicate exception keys (FIXED)
- **Root cause:** dict assignment last-write-wins.
- **Correction:** `load_exceptions` detects duplicate (package, advisory) keys and rejects with both conflicting `affected_version` values preserved in diagnostics.
- **Tests:** identical keys and conflicting scopes rejected.

## A-07 final verification
- All 12 extras exist in `pyproject.toml`; CI installs all; `tests/unit/test_optional_features.py` asserts package availability (fails, not skips); feature test modules execute; `ADR_REQUIRE_PG=1` preserved; no SQLite in `src/`.
- **Python 3.13 compatibility: NEEDS MORE EVIDENCE.** No 3.13 interpreter is installed locally (only a download is available); native-wheel compatibility for media/rag extras could not be verified without external downloads. No dependency upgrades were made to force compatibility.

## Validation evidence
- `pytest -q tests/unit/test_dependency_gate.py tests/unit/test_quality_workflow.py tests/unit/test_optional_features.py` → **45 passed** in 1.19s.
- `ruff check src tests scripts alembic` → clean. `mypy src` → clean (205 files).
- Targeted probes confirmed F1/F2/F3 fixed and F4 authenticated.
- Reuse prior consolidated suite evidence: 2139 passed, 9 skipped (not re-run; changes are localized to gate script/CI/docs/tests).

## Files changed
`scripts/check_dependency_policy.py`, `tests/unit/test_dependency_gate.py`, `tests/unit/test_quality_workflow.py`, `.github/workflows/quality.yml`, `docs/policies/DEPENDENCY_SECURITY_POLICY.md`, this report.

## Verdicts
- A-11 implementation: PASS
- A-11 security: PASS
- A-11 release enforcement: **NEEDS MORE EVIDENCE** (no release workflow)
- A-07 implementation: PASS
- A-07 CI: PASS WITH LIMITATIONS (3.13 compatibility unverified)
- Overall combined acceptance: **PASS WITH LIMITATIONS**

## Git preservation
Main clean at `e6d78cc`; integration worktree uncommitted; 8 worktrees preserved; PR #29 unmerged; `av>=12.0,<16` unchanged; no staging, commits, pushes, PRs, merges, tags, releases or deployments.
