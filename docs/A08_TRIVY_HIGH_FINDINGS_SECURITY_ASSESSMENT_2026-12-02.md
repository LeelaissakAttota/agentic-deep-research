# A-08 — Fresh Trivy Evidence and High-Findings Assessment (2026-12-02)

This is a new, uniquely named report. The prior `A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT.md` is preserved unchanged.

## 1. Executive verdict

**PASS WITH LIMITATIONS.** Historical raw evidence for the 53-finding reassessment was recovered, the exact current release-candidate image digest was identified, and a fresh Trivy 0.76.2 scan completed successfully (exit 0). The fresh scan independently reproduces **53 High finding records / 13 unique advisories / 21 OS packages**, with zero fix-available High findings. Limitations: Trivy provides no dependency path or runtime-reachability proof for Debian packages, so exploitability conclusions below are evidence-based inference (CVSS vectors, package presence, documented compensating controls), not runtime exploitation proof.

No remediation, suppression, dependency upgrade, base-image change, CI change, or Git delivery was performed.

## 2. Historical evidence recovery result

**Recovered.** The raw JSON for the 53-finding reassessment was found in the approved temp evidence area:

- `C:\Users\leela\AppData\Local\Temp\opencode\trivy_after.json`
- Trivy `0.76.2`; `CreatedAt 2026-11-30T18:58:35.406199833Z`; `ArtifactName adr-f05-after:remediated`; `ArtifactID sha256:09d9186d14123006fb473859d074051d3f56ec1bff79d520f6d3f7261c08e264`
- `Metadata.ImageID = sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc`; OS Debian 13.8
- Severity counts: 53 High, 81 Medium, 87 Low, 13 Unknown, 0 Critical

Related recovered files: `trivy_before.json` (54 High, `adr-f05-before:baseline`), `trivy_pinned.json` (53 High), `trivy_candidate.json` (54 High), `trivy_apt.json` (53 High), all in the same temp directory. Note the timeline discrepancy: the reassessment is described in docs as the 2026-11-25/2026-12-01 pass, while its raw scan is timestamped 2026-11-30. This is documented, not resolved.

Historical project evidence (`internal-docs/security-scans/phase2_trivy_final.json`) is a **different scan** and is not represented as the 53-finding evidence.

## 3. Historical 53 versus 56 discrepancy

| Evidence | Image | Base | High | Python build-layer High | Interpretation |
|---|---|---|---:|---:|---|
| `phase2_trivy_final.json` (2026-11-22) | `main-85041af-secfix1`, ImageID `sha256:9137a1c7…` | pinned bookworm-era image, Debian 13.7 | 56 | 5 | Older scan; includes setuptools/msgpack/urllib3 build artifacts |
| `trivy_after.json` (2026-11-30) | `adr-f05-after:remediated`, ImageID `sha256:f7ffadec…` | pinned `python:3.13-slim-trixie@sha256:7249d558…`, Debian 13.8 | 53 | 0 | Later reassessment; build-time pip artifacts removed, libzstd1/passwd fixes applied |
| Fresh scan (2026-12-02) | same digest `sha256:f7ffadec…` | same pinned base | 53 | 0 | Independent reproduction of the 53 set |

The difference is explained by a different image and base, not by contradictory counts. No individual findings were reconstructed from summary counts.

## 4. Exact scanned image and digest

- Current release-candidate image: `adr-f05-after:remediated`
- Immutable digest: `sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc`
- Local `docker image inspect` confirmed `Id` and `RepoDigests` match exactly; created `2026-11-30T18:52:08Z`
- Base image pinned in `Dockerfile:5`: `python:3.13-slim-trixie@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50`
- Selection rationale: `docs/SECURITY_SCAN_SUMMARY.md` (2026-12-01 update) and `docs/SECURITY_DOCKER_REASSESSMENT.md` name this image/digest as the current posture after the F-05 package fixes. No newer or alternative image was substituted.

## 5. Scanner version and database metadata

- Trivy version: `0.76.2` (JSON `Trivy.Version`; scanner image `aquasec/trivy:0.76.2` digest `sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb`)
- Vulnerability DB: `mirror.gcr.io/aquasec/trivy-db:2`, download started `2026-12-02T14:39:41Z`, artifact downloaded `2026-12-02T14:41:52Z`
- Scan/OS detection: `2026-12-02T14:42:16Z`, Debian 13.8, 87 OS packages, 3 language-specific files
- Scanner notices: "Third-party SBOM may lead to inaccurate vulnerability detection"; vendor severities used for some advisories. Trivy 0.77.0 available but not adopted (no upgrade permitted).

## 6. Scan command and exit status

Native evidence command (exit **0**, no `|| true`):

```bash
docker run --rm -v /var/run/docker.sock:/var/run/docker.sock \
  -v "<integration>/internal-docs/security-scans:/out" \
  aquasec/trivy:0.76.2 image --scanners vuln --format json \
  --output /out/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json \
  sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc
```

Execution window `2026-12-02T20:39–20:42 IST` (14:39–14:42 UTC). An initial shell-redirection capture (`…_f7ffadec.json`) was UTF-16; it is retained for transparency but is **not** the authoritative raw evidence. A verification re-run with Trivy's native `--output` produced native UTF-8 bytes (first bytes `7B 0A 20 20`), exit 0. This was an evidence-integrity correction, not a different scan target.

## 7–11. Inventory counts

| Metric | Fresh scan | Historical 53 scan |
|---|---:|---:|
| Total finding records (all severities) | 237 | 234 |
| Unique advisory IDs (all severities) | 105 | not computed |
| Critical | 0 | 0 |
| High | 53 | 53 |
| Medium | 85 | 81 |
| Low | 90 | 87 |
| Unknown | 9 | 13 |
| High unique advisories | 13 | 13 |
| High unique packages | 21 | 21 |
| High Debian OS records / Python records | 53 / 0 | 53 / 0 |
| High with fix version available | 0 | 0 |
| High status `affected` / `fix_deferred` | 46 / 7 | not computed |
| All-severity fix-available records | 8 (2 Medium, 6 Low) | — |

High (advisory, package count, installed version, CVSS v3, status):
- CVE-2026-76642 (9 packages, util-linux family 2.41.5-0+deb13u1, 7.8, affected)
- CVE-2026-78408 (9, same, 7.9, affected)
- CVE-2026-78409 (9, same, 7.0, affected)
- CVE-2026-78410 (9, same, 7.8, affected)
- CVE-2025-69720 (4, ncurses 6.5+20250216-2, 7.8, affected)
- CVE-2026-119373 / 119374 / 119379 (3 × 1, libsqlite3-0 3.46.1-7+deb13u2, 7.8, affected)
- CVE-2026-107494 (3, OpenSSL 3.5.9-1~deb13u1, 7.5, fix_deferred)
- **CVE-2026-124709** (3, OpenSSL 3.5.9-1~deb13u1, 7.5, fix_deferred)
- CVE-2026-16742 (2, systemd libs 257.13-1~deb13u1, 8.8, affected)
- CVE-2026-54369 (1, libacl1 2.3.2-2+b1, 7.1, affected)
- CVE-2026-9538 (1, perl-base 5.40.1-6+deb13u1, 7.5, fix_deferred)

Set comparison `(VulnerabilityID, PkgName)` fresh vs historical 53: **no additions, no removals**. Python target has 0 findings; High findings are exclusively Debian OS packages.

## 12. Per-finding inventory reference

Authoritative raw evidence (full machine-readable records with CVSS, CWE, layer digests, PURLs, titles, references):
`.worktrees/adr-completion-integration/internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json`

## 13. Risk-ranked findings

1. **Highest residual exposure — OpenSSL QUIC DoS:** CVE-2026-124709 and CVE-2026-107494, CVSS 7.5 `AV:N/AC:L/PR:N/UI:N`, present in `libssl3t64`, `openssl`, `openssl-provider-legacy` at `3.5.9-1~deb13u1`, status `fix_deferred`. Network attack vector with no privileges required; indirect reachability via TLS clients. Version changed from `3.5.7-1~deb13u3` in the older 56 scan; status remains unfixed.
2. **Local privilege escalation family:** CVE-2026-16742 (systemd-homed, 8.8) and util-linux CVE-2026-76642/78408/78409/78410 — require local code execution/privileges; container runs as uid 10001 with all capabilities dropped and no login shell.
3. **SQLite FTS5 advisories:** CVE-2026-119373/119374/119379 — app persistence uses psycopg/PostgreSQL, so indirect; no fix in report.
4. **ncurses / perl / libacl:** low reachability in a headless runtime; perl `fix_deferred`.
5. **CVE-2026-85091 (zlib1g):** **absent** from the fresh scan and from the 53-finding historical scan — the pinned OS fix removed it. It is not an active finding; do not reclassify historical evidence as current.

Classification summary: 7 `fix_deferred` records (OpenSSL family + perl) = potentially actionable / no fix currently available; 46 `affected` = no fix currently available; 0 defensible false positives declared; 0 confirmed actionable High upgrades.

## 14. Remediation recommendations (approval required)

1. Keep the current base digest and record the 53 findings as residual risk with compensating controls; do not mass-upgrade.
2. Commission a runtime reachability trace for OpenSSL (highest network exposure) before any base-image decision.
3. Re-scan with a fresh DB on every base digest or lockfile change; retain raw JSON in `internal-docs/security-scans/` with dated filenames.
4. Prepare exception records for A-11 with owner/reviewer/expiry; use this fresh evidence as the authoritative input.
5. Preserve the historical 56-finding JSON strictly as the older bookworm-era scan; never as evidence for the current image.

## 15. Compatibility concerns

No changes proposed to `av>=12.0,<16`, faster-whisper, FFmpeg or Python constraints. PR #29 remains unmerged. Base image stays digest-pinned. Any future OS or Python dependency upgrade requires separate compatibility analysis and owner authorization.

## 16. Remaining evidence gaps

- Trivy JSON does not provide dependency paths or proof of runtime reachability for Debian OS packages; conclusions 2–4 above are inference, not exploit verification.
- Scanner warning: third-party SBOM may affect accuracy; vendor-severity fallback used for some advisories.
- Documentation dates (2026-11-25 / 2026-12-01) differ from the raw reassessment timestamp (2026-11-30); historical provenance note retained.
- No runtime PoC or layer-by-layer package-usage evidence was produced (out of scope).

## 17. Exact raw evidence location

- Authoritative native JSON: `.worktrees/adr-completion-integration/internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json`
- Retained UTF-16 shell capture (not authoritative): `…/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec.json`
- Scanner stderr: `C:\Users\leela\AppData\Local\Temp\opencode\trivy_fresh_2026-12-02_native.err`
- Recovered historical 53 raw JSON: `C:\Users\leela\AppData\Local\Temp\opencode\trivy_after.json`

## 18. Git / worktree preservation confirmation

Main: `main` @ `e6d78cc`, only pre-existing `?? docs/project/`. Integration: `adr-completion-integration` @ `e6d78cc`, 0 staged files; only the two new Trivy JSON files and this report were added by this task (the original A-08 report, all historical JSON files, and all eight worktrees are unchanged). No staging, commits, pushes, PR changes, merges, tags, or deployments.

**Verdict: PASS WITH LIMITATIONS.**
