# FV-17 Part A — Container High-Findings Remediation Plan (PROPOSAL ONLY)

**Status:** ⏳ Proposed, not applied. No `Dockerfile`, image, `pyproject.toml`, `uv.lock`, CI workflow or exception file was changed. Every owner decision field below is intentionally **blank**.

**Evidence basis:** `docs/security/DEPENDENCY_SECURITY_AUDIT.md` and the 53-row register in `docs/security/findings/`. Scanned image `sha256:f7ffadec…` (`adr-f05-after:remediated`), base `python:3.13-slim-trixie@sha256:7249d558…`, Debian 13.8, Trivy 0.76.2, `CreatedAt 2026-12-02T14:42:16Z`.

## 1. What the evidence already proves about fixes

| Fact | Value |
|---|---|
| High finding records | 53 |
| Unique High advisories | 13 |
| High records with `FixedVersion` in raw JSON | **0** |
| Scanner statuses | 46 `affected`, 7 `fix_deferred` |
| Previously applied exact fixes (historical, already in `Dockerfile:21-25`) | `libzstd1=1.5.7+dfsg-1+deb13u1` (removed High CVE-2026-124851), `passwd=1:4.17.4-2+deb13u1` (removed Unknown CVE-2026-135901) |
| Effect of those applied fixes | High **54 → 53**, Unknown **15 → 13**; Critical remained 0 |
| Alternative base digest already tested | `sha256:168d3a5d10f…` produced identical package versions and counts — no remediation benefit |

**Consequence:** there is **no evidenced exact fixed version to propose for any of the current 53 High records**. Naming a version would be fabrication. The only exact versions that can be stated are the two fixes already applied (above) and the pinned base digest.

## 2. Proposed actions (priority order; none applied)

| # | Action | Exact version/digest | Expected findings removed | Risk | Owner decision |
|---|---|---|---:|---|---|
| P1 | Re-scan the exact digest with a fresh Trivy DB and native `--output`; retain raw JSON under `internal-docs/security-scans/` with a dated filename | Scan target `sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc`; scanner 0.76.2 (or an owner-approved newer version) | **0** (closes the evidence gap; does not remediate) | Low: read-only scan. Requires a scanner/tooling decision. |  |
| P2 | If P1 reports a `FixedVersion` for any High advisory, pin **that exact Debian version** from the fresh report and smoke-test; otherwise apply **no** upgrade | **None from current evidence**; any future version must be copied verbatim from the fresh `FixedVersion` field | 0 now; per-advisory record count only if a fix actually appears (e.g. 3 OpenSSL records per CVE, 9 per util-linux CVE) | Medium: base-package pin can change transitive OS packages; `av>=12.0,<16` and the `libzstd1`/`passwd` pins must remain untouched. |  |
| P3 | Commission a runtime reachability trace for OpenSSL (CVE-2026-107494, CVE-2026-124709; 6 records) from the pinned digest | No version change | 0 unless applicability is confirmed and a fix exists | Low (analysis). Trivy does not provide OS package dependency paths; conclusion would still be inference without a trace. |  |
| P4 | If owner accepts residual risk, create **specific** exception records for the remaining High findings with the full evidence field set and a named owner/reviewer/expiry (≤180 days) | No version change | 0 CVEs removed; up to 53 findings become *exception-waived* in the gate, **not** absent from the image | Governance: exceptions must not be blanket; an expired/incomplete exception becomes blocking. |  |
| P5 | Keep compensating controls and re-scan on every base digest or lockfile change; do not publish the service on a public interface without a TLS/reverse-proxy boundary | Base digest `sha256:7249d558…` unchanged; `av>=12.0,<16` unchanged | 0 | Low; preserves current posture. |  |
| P6 | Do **not** adopt the distroless alternative (historical 2 Critical / 119 High) or the untested newer base digest | `Dockerfile.distroless` rejected historically (archived, unsupported); `sha256:168d3a5d10f…` tested with no count change | 0 | Avoids regression; base-digest change would still require owner authorization. |  |

## 3. Compatibility constraints that must not be weakened

- `av>=12.0,<16` — PyAV 16 removes `av.open(metadata_errors=...)`, which faster-whisper 1.2 uses; PR #29 remains unmerged. No upgrade proposed.
- Base image stays digest-pinned at `python:3.13-slim-trixie@sha256:7249d558…`; the two pinned OS fixes (`libzstd1`, `passwd`) remain.
- No application dependency, lockfile, migration/schema, or CI change is proposed by this plan.
- No finding is dismissed solely because it is transitive; no false positive is declared.

## 4. Tests to rerun **if** any proposed action is ever applied (not run now)

1. `uv lock --check --offline` and `uv sync --frozen --extra test` (lock consistency).
2. `ruff check .` ; `mypy src` ; `mypy --platform win32 src`.
3. Focused tests plus one full suite under the Part-B pytest lock protocol (`ADR_REQUIRE_PG=1`, test DB `adr_test` on `127.0.0.1:5433`; never port 5434).
4. Clean `docker build` of the exact digest and smoke checks: `/health`, `/ready`, `/version` → 200; `id -u` → `10001`; verify `cap_drop: [ALL]`, `no-new-privileges`, loopback publish.
5. Fresh Trivy scan of the rebuilt digest, native JSON output, zero-fix masking disabled; compare `(VulnerabilityID, PkgName)` sets against the 53-record baseline and retain the dated raw JSON.
6. If P4 is chosen, validate each exception with `scripts/check_dependency_policy.py` (exact version match, non-empty owner/reviewer/justification, ≤180-day expiry, no wildcards).

**Part A itself ran no full pytest, no DB test and no container build/scan** — this section lists only future revalidation, not completed work.

## 5. Owner decision register (BLANK — awaiting owner)

| Decision | Owner answer |
|---|---|
| Approve P1 fresh re-scan / authorise scanner tooling |  |
| Approve P2 exact-version upgrades if a fix appears (compatibility sign-off incl. `av>=12.0,<16`) |  |
| Approve P3 reachability trace and base-image/digest change if warranted |  |
| Approve P4 residual-risk exceptions (owner, reviewer, expiry, justification) |  |
| Accept P5/P6 posture and compensating controls |  |
| Name the security owner/reviewer for exceptions |  |

**Verdict:** ⏳ **PROPOSAL ONLY.** The single actionable upgrade from the older scan was already applied; the current 53 High records have no fix in evidence, so no version-specific remediation can be honestly proposed without a fresh scan.
