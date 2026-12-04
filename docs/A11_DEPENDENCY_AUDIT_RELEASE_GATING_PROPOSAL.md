# A-11 — Dependency Audit Release Gating Proposal

Status: investigation and proposal only. No CI, policy, dependency or workflow changes were made.

## Scope
Assess whether dependency security auditing is enforced as a release requirement, evaluate the current gate against the policy dimensions, and propose a release-gating policy for owner approval.

## Evidence examined
- `.github/workflows/quality.yml`: `validate`, `dependency-audit`, `optional-features` jobs; triggers `push`/`pull_request` to `main` and `workflow_dispatch`.
- `scripts/check_dependency_policy.py` (exit codes 0/1/2; `BLOCKING_SEVERITIES = {CRITICAL, HIGH}`).
- `internal-docs/security-scans/dependency_exceptions.json` (currently `{"exceptions": []}`).
- `docs/policies/DEPENDENCY_SECURITY_POLICY.md`, `docs/SECURITY_GUIDELINES.md`, `docs/SECURITY_SCAN_SUMMARY.md`.
- `tests/unit/test_quality_workflow.py` (workflow structure assertions).
- `internal-docs/security-scans/phase2_pip_audit_final.json` (0 findings over 32 locked runtime dependencies).
- `pyproject.toml`, `uv.lock`, `pyproject.toml` `av>=12.0,<16` constraint and PR #29 context.

## Current state (exact findings)

| Dimension | Current behaviour | Gap / note |
|---|---|---|
| Audit tools | `pip-audit` via `uvx`; Trivy/Docker Scout evidence retained from 2026-11-22/25 | Trivy is **not** wired into CI; only documented evidence |
| PR validation | `validate` runs tests/Ruff/MyPy + `uv lock --check --offline`; `dependency-audit` runs **only** when repo var `ADR_DEPENDENCY_AUDIT_ENABLED=true` or manual dispatch | **Audit not mandatory on PRs** |
| Main-branch validation | Same conditional audit; no tag/release trigger | **Audit not guaranteed on `main` or at release** |
| Exit-code handling | `pip-audit ... \|\| true` then `check_dependency_policy.py` returns 1 on blocking findings, 2 on parse errors | Audit-tool failure is masked; a stale/partial JSON could be evaluated; parse errors fail (good) |
| Severity thresholds | Critical + High blocking; unknown severity treated as blocking (conservative) | Reasonable; Medium/Low informational |
| Transitive deps | pip-audit sees the synced environment | Covers installed transitives of all synced extras, not only production |
| Dev vs production | `uv sync --frozen --extra test` installs dev/test tools; no `--no-dev` export in the gate | **Policy doc says dev-only findings are non-blocking, but the script does not distinguish them** |
| Exceptions | `valid_exception` requires `package`, `id`, `severity`, `justification`, `expires`; date must not be past | Does **not** enforce `owner`, `reviewer`, `compensating_controls` or max 180-day expiry despite policy §4 |
| Advisory freshness | Live PyPI/OSV at job time; no retained timestamp/artifact in repo | Evidence retention gap; Trivy DB freshness evidence exists only in local docs |
| Lockfile consistency | `uv lock --check --offline` in `validate`; `uv sync --frozen` in audit | Consistent; check runs in different jobs |
| Release evidence | No release job, no archived audit report | No auditable release artifact |

Documentation note: `SECURITY_GUIDELINES.md` says the job "previously used `continue-on-error: true`"; the current workflow contains no `continue-on-error`. `test_quality_workflow.py` asserts the historical string in documentation, not in the workflow itself.

## Proposed release-gating policy (for approval, not implemented)

### Blocking conditions
1. Any Critical vulnerability in production dependencies or the container image.
2. Any High vulnerability that is (a) reachable from application code, (b) in a runtime-required package, or (c) has an available fix that is not applied.
3. Any High/Critical finding without a valid, unexpired exception.
4. Audit tool failure, missing report, or parse error (no `|| true` masking).
5. Lockfile inconsistency (`uv lock --check`) or unpinned base image.

### Warning conditions
- Medium/Low findings, tracked but non-blocking.
- Findings in dev/test-only dependencies, reported with evidence but not blocking.
- Live-service or optional-extra findings that are not installed in the release image.

### Exceptions
- Must record `package`, `id`, `severity`, `justification`, `compensating_controls`, `owner`, `reviewer`, `created`, `expires` (max 180 days).
- Expired or incomplete exceptions become blocking automatically.
- Each exception needs named owner and reviewer; expiry triggers review, not silent renewal.

### Required CI evidence
- PR: `validate` (mandatory) + audit job (make mandatory once advisory DB network is accepted).
- Main: same as PR, audit report archived as a job artifact with timestamp, scanner version, advisory source and exit code.
- Release/tag: explicit release job that re-runs lock check, pip-audit and Trivy on the exact image digest; publish evidence with the release.
- Separate production-only requirements export (`uv export --no-dev`) so dev/test findings are classified correctly.

### Owner
Security owner (to be named by owner) approves exceptions; CI/release owner approves policy changes; OpenCode implements only after authorization.

## Interaction with A-08's 53 High findings
- Under the proposed policy, the 53 High base-OS findings are **not automatically blocking** only if they are documented with reachability evidence, have no available fix, and are covered by valid time-limited exceptions with compensating controls.
- Today `dependency_exceptions.json` is empty and no Trivy gate exists, so the 53 findings are **outside automated enforcement entirely**. They would become blocking immediately if a Trivy gate using "High without valid exception = fail" were enabled.
- Therefore A-11 implementation must follow A-08 evidence completion (fresh scan + per-finding exceptions), otherwise the release pipeline would fail for reasons not yet triaged.

## Implementation dependencies
- A-08: raw scan JSON and per-finding exception records.
- CI changes to `quality.yml` (authorized separately).
- Possible `check_dependency_policy.py` changes for exception field validation and production/dev split (authorized separately).
- No dependency upgrades are required by this proposal; `av>=12.0,<16` is preserved.

## Open questions
- Is network access to an advisory database acceptable as a mandatory PR gate, or must audit remain release-only?
- Who is the named security owner for exceptions and expiry review?
- Should High findings in optional extras be blocking when those extras ship in released images?
- What evidence retention period and artifact store are required?

## Owner decisions required
1. Approve the blocking/warning policy above.
2. Decide whether audit becomes mandatory on PRs, on `main`, or only at release.
3. Approve adding a Trivy gate and accept A-08 exception preparation as its prerequisite.
4. Name the exception owner/reviewer and set expiry length (proposed: 180 days).

**Verdict: READY FOR APPROVAL** — the proposal is complete; implementation requires explicit owner authorization.
