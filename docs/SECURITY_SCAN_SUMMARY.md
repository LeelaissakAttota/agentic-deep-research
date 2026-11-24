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

Owner direction: change the base image and re-scan. The distroless alternative had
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
