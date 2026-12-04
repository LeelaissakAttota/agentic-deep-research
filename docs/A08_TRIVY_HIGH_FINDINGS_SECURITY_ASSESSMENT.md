# A-08 — Trivy High Findings Security Assessment

Status: investigation only. No suppressions, upgrades, lockfile changes or CI security-gate changes were made.

## Scope
Investigate the reported "53 High" Trivy findings, preserve the evidence, distinguish finding records from unique vulnerabilities, classify risk, and produce a prioritized remediation plan requiring owner approval.

## Evidence examined
- Raw scanner report: `internal-docs/security-scans/phase2_trivy_final.json` (Trivy 0.76.2, fresh DB, 2026-11-22, scan commit `85041af`).
- Raw earlier report: `internal-docs/security-scans/phase2_trivy_image.json`.
- `internal-docs/security-scans/README.md`, `phase2_pip_audit_final.json` (0 Python vulnerabilities).
- Integration docs: `SECURITY_SCAN_SUMMARY.md`, `SECURITY_DOCKER_REASSESSMENT.md`, `SECURITY_RISK_ACCEPTANCE.md`, `KNOWN_LIMITATIONS.md`, `docs/policies/DEPENDENCY_SECURITY_POLICY.md`.
- `Dockerfile` / `docker-compose.yml` compensating controls and `pyproject.toml` `av>=12.0,<16` constraint.
- Trivy CLI is not installed locally; **no new scan was performed** (evidence reused, not fabricated).

## Executive security summary
- The available raw Trivy JSON contains **56 High-severity finding records**, representing **18 unique advisory IDs** across **25 packages**.
- The project's current figure of **53 High** comes from a later 2026-11-25 trixie-base reassessment; its raw JSON is **not retained in the repository**. Only category-level and count-level evidence survives. Therefore a per-finding inventory of the exact 53 cannot be produced from current evidence.
- Of the 56 raw records: **51 Debian OS records**, **5 Python build-layer artifact records**; **6 records have a fixed version available**, **1 is `fix_deferred`**, **49 are `affected` with no fix version in the report**.
- Zero Critical findings in the final scan. pip-audit over the locked runtime set reported 0 vulnerabilities.
- Risk is concentrated in base-OS libraries with local-privilege or indirect reachability; the highest network-reachable items are Python build-layer artifacts that the docs state are removed from the runtime image, plus OpenSSL/zlib advisories with no trixie fix at scan time.

## Finding count reconciliation
| Figure | Source | Evidence quality |
|---|---|---|
| 56 High | `phase2_trivy_final.json` (raw JSON, 2026-11-22 bookworm-based final image) | Complete machine-readable inventory available |
| 54 → 53 High | `SECURITY_DOCKER_REASSESSMENT.md`: `libzstd1` and `passwd` fixes applied | Documented only; no post-fix raw JSON retained |
| 53 High | `SECURITY_SCAN_SUMMARY.md:54`, trixie base 2026-11-25, `KNOWN_LIMITATIONS.md` | Documented count + category table; no raw JSON |

**53 finding records ≠ 53 unique vulnerabilities.** In the rawscan, 56 records collapse to 18 unique advisory IDs because util-linux CVEs repeat across 9 packages. The same multiplicity likely applies to the 53 figure, but cannot be proven without its raw report.

## Finding inventory (raw JSON, 56 records → 18 unique advisories)

| Advisory | Package(s) (record count) | Installed version | Fix in report | CVSS v3 | Status | Reachability / classification |
|---|---|---|---|---|---|---|
| CVE-2026-76642 | util-linux family (9) | 2.41.5-0+deb13u1 / 1:4.16.0-2… | none | 7.8 | affected | Local mount helper; not applicable without local code execution |
| CVE-2026-78408 | util-linux family (9) | same | none | 7.9 | affected | `nsenter --join-cgroup`; local privileged operation |
| CVE-2026-78409 | util-linux family (9) | same | none | 7.0 | affected | X-mount.subdir symlink escape; local |
| CVE-2026-78410 | util-linux family (9) | same | none | 7.8 | affected | restricted bind mounts; local |
| CVE-2025-69720 | libncursesw6, libtinfo6, ncurses-base, ncurses-bin (4) | 6.5+20250216-2 | none | 7.8 | affected | Terminal handling; indirect, requires user interaction |
| CVE-2026-119373 | libsqlite3-0 (1) | 3.46.1-7+deb13u2 | none | 7.8 | affected | FTS5 DoS; app uses psycopg, not this library, for persistence |
| CVE-2026-119374 | libsqlite3-0 (1) | same | none | 7.8 | affected | Corrupted FTS5 index; same reachability note |
| CVE-2026-119379 | libsqlite3-0 (1) | same | none | 7.8 | affected | Crafted session changesets; same reachability note |
| CVE-2026-124709 | libssl3t64, openssl, openssl-provider-legacy (3) | 3.5.7-1~deb13u3 | none | 7.5 | affected | QUIC stream DoS; indirect TLS exposure — **highest-priority residual** |
| CVE-2026-16742 | libsystemd0, libudev1 (2) | 257.13-1~deb13u1 | none | 8.8 | affected | systemd-homed local privilege escalation; no homed service in image |
| CVE-2026-54369 | libacl1 (1) | 2.3.2-2+b1 | none | 7.1 | affected | Symlink traversal; local privilege required |
| CVE-2026-85091 | zlib1g (1) | 1:1.3.dfsg+really1.3.1-1+b1 | `1:1.3.dfsg+really1.3.1-1+deb13u1` | 8.1 | **fixed** | Heap overflow; **upgrade available** |
| CVE-2026-9538 | perl-base (1) | 5.40.1-6+deb13u1 | none | 7.5 | fix_deferred | Archive-Tar DoS; local utility, not app-called |
| CVE-2025-47273 | setuptools (1) | 70.3.0 | 78.1.1 | 8.8 | fixed | Build-layer artifact; removed from runtime venv per docs |
| CVE-2026-114613 | msgpack (1) | 1.1.2 | 1.2.3 | 7.5 | fixed | Build-layer artifact; not imported by app at runtime |
| GHSA-6v7p-g79w-8964 | msgpack (1) | 1.1.2 | 1.2.1 | 7.5 | fixed | Build-layer artifact; same note |
| CVE-2026-97687 | urllib3 (1) | 2.7.0 | 2.8.0 | 8.1 | fixed | Build-layer artifact; locked runtime already uses 2.8.0 |
| CVE-2026-97689 | urllib3 (1) | 2.7.0 | 2.8.0 | 7.5 | fixed | Build-layer artifact; same note |

Package grouping (records): util-linux family 9 × 4 CVEs = 36; libsqlite3-0 3; libssl3t64/openssl family 3; libsystemd0/libudev1 2; libncursesw6/libtinfo6/ncurses-base/ncurses-bin 4; zlib1g 1; libacl1 1; perl-base 1; Python artifacts 5. Total 56.

## Risk classification
1. **Confirmed actionable:** `zlib1g` (CVE-2026-85091, fix version present in report) — one focused base-package upgrade with compatibility test.
2. **Potentially actionable — more evidence required:** OpenSSL family (CVE-2026-124709) and libsqlite3-0 advisories — network-reachable in principle but indirect for this app; need explicit package-upstream fix status for the pinned digest and a reachability trace from the runtime image.
3. **Not reachable / not applicable with evidence:** Python build-layer artifacts (setuptools, msgpack, urllib3) — docs state build-time pip artifacts are uninstalled and the runtime venv does not import them; locked runtime already carries urllib3 2.8.0. `systemd-homed`, mount helpers and `Archive-Tar` are not invoked by application code.
4. **Fixed upstream — upgrade available:** zlib1g; the five Python artifacts (but only relevant to build layer).
5. **No fix currently available:** 49 `affected` records plus 1 `fix_deferred`, per `SECURITY_DOCKER_REASSESSMENT.md` (no trixie fix at scan time).
6. **False positive:** none declared. No finding is dismissed solely for being transitive.

## Risk-ranked remediation plan (approval required)
1. **P1** — Re-scan the current digest with a fresh Trivy DB and retain the raw JSON (closes the 53-vs-56 evidence gap). This is the prerequisite for any per-finding acceptance.
2. **P2** — Apply the single available base fix (`zlib1g`) with a smoke test; do not batch-upgrade unrelated OS packages.
3. **P3** — Produce a runtime reachability trace for OpenSSL and libsqlite3-0 from the pinned image; if reachable, escalate to owner for a base-image change decision.
4. **P4** — Record the residual 53 (or updated count) as time-limited exceptions with `owner`, `created`, `expires`, `justification`, `compensating_controls` and reviewer reference in `internal-docs/security-scans/dependency_exceptions.json` (currently empty).
5. **P5** — Keep compensating controls (non-root uid 10001, `cap_drop: [ALL]`, loopback binds, no login shell, digest pin) and re-scan on every base digest or lockfile change.

## Upgrade compatibility concerns
- `av>=12.0,<16` must be preserved; PyAV 16 removes `av.open(metadata_errors=...)` used by faster-whisper 1.2. Any change needs Python-version, FFmpeg and test-impact analysis plus separate owner authorization (PR #29 stays unmerged).
- No application dependency upgrade is proposed here; `uv.lock --check` currently passes and pip-audit reports 0 locked-runtime vulnerabilities.

## Findings requiring owner approval
- Whether to accept residual High findings as exceptions (and their expiry).
- Whether to change the container base image or digest for P2/P3.
- Whether to add a Trivy-based CI gate (A-11 cross-dependency).

## Open questions
- Can the 2026-11-25 trixie raw Trivy JSON be recovered from CI artifacts or local temp storage? Without it, the exact 53-item inventory is unavailable.
- Does the current pinned digest still have no fix for the 49 `affected` records after 10 days of advisory updates?
- Are any of the 53 findings from packages actually used at runtime (not merely shipped)?

**Verdict: NEEDS MORE EVIDENCE** — the 56-record raw inventory is complete and classified, but the exact 53-finding reassessment lacks raw scan evidence; no per-finding acceptance is proposed without a fresh scan.
