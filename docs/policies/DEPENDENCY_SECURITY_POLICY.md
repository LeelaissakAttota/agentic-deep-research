# Dependency Security Policy (A-11)

Status: implemented (executable gate + CI enforcement). Applies to Python dependencies and container images.

## 1. Gate architecture

`scripts/check_dependency_policy.py` is the single enforcement point:

| Subcommand | Purpose |
|---|---|
| `audit` | Evaluate pip-audit JSON against severity + exception policy (production-only classification available) |
| `digest` | Verify immutable image digest and scan-evidence completeness |
| `release` | Combined release gate (digest + evidence + findings) |
| `a08` | Interpret the Trivy A-08 evidence baseline |
| `classify` | Print production / build / optional dependency groups |

Exit codes: `0` pass, `1` blocked by policy, `2` usage/parse/scanner error. Scanner execution errors are distinct from vulnerability findings and never silently pass.

## 2. Dependency classification

- **Production closure:** generated from `uv.lock` via `uv export --frozen --no-dev --no-emit-project` into `requirements-prod.txt`; it includes **all transitive production packages** (e.g. `urllib3`, `annotated-doc`). This is the authoritative artifact used for auditing.
- **Build:** `build-system.requires`.
- **Optional:** each `project.optional-dependencies` group (test, dashboard, rag, media, ocr, s3, memory, queue, tracing, graph, export).
- **Transitive:** never treated as harmless solely because it is transitive; the production closure includes them.

CI audits the production closure directly with `pip-audit -r requirements-prod.txt`, then passes `production-closure.json` to the gate. Auditing by direct-dependency name is prohibited. Missing or empty closure fails closed. Excluded non-production packages are reported explicitly, never dropped silently. No second dependency definition is created.

## 3. Severity policy

| Severity | Policy |
|---|---|
| Critical | Block; cannot be waived automatically |
| High | Block unless a valid approved exception exists |
| Medium | Report and track |
| Low | Report |
| Unknown | Fail closed (block) |

## 4. Exception lifecycle

Exceptions live in `internal-docs/security-scans/dependency_exceptions.json`. Every exception must include: `id`, `package`, `affected_version`, `severity`, `technical_justification`, `business_justification`, `owner`, `reviewer`, `approval_date`, `expires`, `mitigation`, `evidence_ref`.

- Maximum validity: **180 days** (enforced).
- Expired exceptions fail the gate.
- All identity/justification fields must be non-empty strings; null, empty, whitespace-only and wrong types are rejected (no `str(None)` coercion).
- `affected_version` is matched exactly or via PEP 440 specifiers (e.g. `>=1.0,<2.0`); prefix/substring and wildcard matching are rejected. Unparseable versions fail closed and remain blocking.
- Package identity is case-insensitive; advisory identity is exact (case-insensitive). A package/advisory/version mismatch never waives a finding.
- Duplicate exception keys (package + advisory) are rejected with both conflicting records reported; last-write-wins is prohibited.
- Wildcards are rejected; no blanket waiver for all 53 A-08 High findings.
- Critical findings cannot receive an automatic waiver.
- Invalid exceptions are reported and fail the gate.

## 5. Exact image digest release gate

- Uses `sha256:<64 hex>` digests only (no mutable tags).
- Expected and actual digests must match; missing/invalid digest fails.
- Evidence must record `scanner_version`, `scan_timestamp`, `command`, `raw_result_ref`.
- `release-audit` is a **manual pre-flight check** on `workflow_dispatch` with explicit digest inputs; unresolved High findings block that check.
- **Automatic release enforcement is NOT IMPLEMENTED**: this repository has no release/publish workflow. `release-audit` must not be described as a mandatory release gate until a release workflow exists and calls it. This is a documented remaining blocker.
- Historical scan evidence is preserved under `internal-docs/security-scans/`.

## 6. A-08 integration (current evidence baseline)

Authoritative evidence: `docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT_2026-12-02.md` and `internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json`.

The gate's `a08` subcommand authenticates the evidence (requires `Results`, non-empty vulnerabilities, matching `ArtifactName` digest `sha256:f7ffadec…`, `CreatedAt` and Trivy metadata) and reports: 237 total records, 105 unique advisories, 0 Critical, 53 High records, 13 unique High advisories, 0 High findings with an available fix, CVE-2026-124709 present (`fix_deferred`), CVE-2026-85091 absent. Empty, missing, malformed or unauthenticated evidence is rejected (never a zero-vulnerability PASS). OS-package reachability is **not** proven by Trivy; this is documented as a limitation.

Do not misrepresent the older 56-finding Bookworm-era scan as current. No blanket suppression is authorized.

## 7. CI integration

- `dependency-audit` is mandatory on PRs and main (no conditional skip).
- Pinned `pip-audit==2.9.0`, JSON output, no `|| true`; audit runs against `requirements-prod.txt` (complete production closure).
- Machine-readable evidence (report, manifest, requirements, closure) uploaded with `if: always()`; readable summary printed by the gate.
- `release-audit` is a manual pre-flight check (see §5); automatic release enforcement remains NOT IMPLEMENTED.

## 8. Remediation

Apply available fixes only after compatibility assessment (especially `av>=12.0,<16`). Keep `uv.lock` consistent. Re-scan on every base digest or lockfile change. Do not claim "zero vulnerabilities".
