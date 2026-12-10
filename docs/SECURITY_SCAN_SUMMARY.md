# Security Scan Summary (published, sanitized)

This is the **public, sanitized** summary of the dependency and container-image
scans executed on 2026-11-22. The raw machine-readable reports and any evidence
containing local machine paths remain local-only under `internal-docs/security-scans/`
and are intentionally not published.

## Dependency scan

- Tool: `pip-audit` 2.10.1, run over the 32 locked runtime dependencies exported
  from `uv.lock` (development dependencies excluded).
- Result: **0 known vulnerabilities** in both the initial and final scans.

## Container image

- Base: digest-pinned `python:3.13-slim`.
- Build: `uv sync --frozen --no-dev --no-editable` with pinned `uv`.
- Runtime user: non-root `appuser` (uid 10001); port `8000/tcp`; HEALTHCHECK.
- The Critical finding from the first scan (`uv 0.11.33`, `GHSA-hq85-5cpj-mr62`)
  was remediated by pinning `uv==0.13.4`. No application dependency or lockfile
  change was needed.

## Final image findings

| Scanner | Critical | High | Medium | Low | Unknown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Trivy 0.76.2 (fresh DB) | 0 | 56 | 105 | 88 | 7 |
| Docker Scout | 0 | 109 total findings | — | — | — |

## Triage of the 56 High findings

- **51 findings (22 Debian OS packages) — NO FIX AVAILABLE.** `apt-cache policy`
  inside the image shows `Candidate == Installed` for all 22 packages, and the
  pinned base digest is still the current upstream `python:3.13-slim` digest.
- **5 findings — NOT AFFECTED at runtime.** These are Python build-layer
  artifacts (`setuptools 70.3.0`, `msgpack 1.1.2`, `urllib3 2.7.0`) left under
  pip's vendored tree. The application virtual environment contains only the
  fixed `urllib3 2.8.0`; no vulnerable `dist-info` is present in the final
  filesystem and the vendored copies are not imported by the application.

No finding was suppressed to improve the score. **The image is not claimed to be
vulnerability-free.** Re-scan after any base-image or dependency change.

## 2026-11-25 update — base-image change and re-scan

Owner direction: change the base image and re-scan. The distroless alternative (archived, unsupported) had
already been rejected (2 Critical / 119 High). This pass switched the digest-pinned
base from `python:3.13-slim` (bookworm) to `python:3.13-slim-trixie`
(`sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50`) and
removed build-time `pip`/`setuptools`/`wheel` after the frozen sync so pip's
vendored `urllib3`/`msgpack`/`setuptools` copies are not shipped.

- Build: `docker build --tag agentic-deep-research:trixie-scan2 .` — exit 0.
- Trivy 0.76.2, fresh DB, `--scanners vuln --severity CRITICAL,HIGH`: **0 Critical, 53 High**.
  This is 3 fewer High findings than the 56 recorded above; all remaining High findings are
  Debian OS packages without an upstream fix on the pinned base.
- Smoke: temporary container returned `/health` 200, `/ready` 200, `/version` 200;
  `id -u` confirmed `10001`; container removed afterwards.
- The previous 0 Critical / 56 High row is retained above as the historical 2026-11-22 result.

The image is still **not** claimed to be vulnerability-free; 53 High findings are
documented with compensating controls (non-root runtime, dropped capabilities,
loopback publish, offline-first defaults).

## 2026-12-01 update — fresh scan and F-05 package fix

Fresh baseline (scanner Trivy **0.76.2**, `aquasec/trivy:0.76.2` digest
`sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb`,
fresh vulnerability DB, `image --scanners vuln --format json`, Debian 13.8):

| Image | Manifest digest | Critical | High | Medium | Low | Unknown |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Before (`adr-f05-before:baseline`, original pinned base `7249d558…`) | `sha256:07f7c9704b95fbbbb73fb20907383eeee98fcfbcc0f834faae87a2809372bd6a` | 0 | 54 | 79 | 81 | 15 |
| After (`adr-f05-after:remediated`, same pinned base + version-pinned OS fixes) | `sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc` | 0 | 53 | 79 | 81 | 13 |

Only three findings in the baseline scan had upstream fixes: `libzstd1`
`1.5.7+dfsg-1` → `1.5.7+dfsg-1+deb13u1` (High, CVE-2026-124851) and
`passwd`/`login.defs` `1:4.17.4-2` → `1:4.17.4-2+deb13u1` (Unknown,
CVE-2026-135901). The Dockerfile now installs those **exact versions** from
`trixie-security`; no floating `apt-get upgrade` or scanner exclusion was used.
A rebuild on the newest upstream `python:3.13-slim-trixie` digest
(`sha256:168d3a5d10f…`) was tested and produced identical package versions and
counts, so the base digest was not changed.

**Residual risk:** 53 High findings remain in Debian base packages
(util-linux family CVE-2026-76642 / CVE-2026-78408–78410, OpenSSL
CVE-2026-107494 / CVE-2026-124709, ncurses CVE-2025-69720, perl-base
CVE-2026-9538, libacl1 CVE-2026-54369, systemd libraries CVE-2026-16742 and
others) with `Candidate == Installed` and no upstream fix available on the
pinned base. `libsqlite3-0` findings are Debian OS-package findings shipped by
the base image; the application still uses only PostgreSQL and Ruff bans
`sqlite3` / `aiosqlite` imports. Compensating controls remain: non-root uid
10001, loopback-only publish, offline-first default and no claimed remote CI
success. The image is **not** vulnerability-free.
