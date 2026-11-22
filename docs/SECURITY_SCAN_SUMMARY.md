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
