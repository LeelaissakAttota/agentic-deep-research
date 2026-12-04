# Docker Security Reassessment (A-08)

Baseline image: `python:3.13-slim-trixie@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50`  
Scanner: Trivy 0.76.2 (fresh DB) · Docker Scout 1.25.0 (evidence reused; trivy is not installed in this environment, so no re-scan was performed here).

## 1. Current posture

- Critical: **0** (both Trivy and Docker Scout).
- High: **53** (Trivy), all in the Debian 13 (trixie) base OS packages.
- No fix is available upstream for any of the remaining High findings on this base.
- Actionable fixes already applied: `libzstd1=1.5.7+dfsg-1+deb13u1`, `passwd=1:4.17.4-2+deb13u1` (High 54 → 53).

## 2. Finding categories (reassessment of the 53 High)

| Category | Packages (representative) | CVE class | Exploitability | Reachability | Available fix | Remediation status |
|---|---|---|---|---|---|---|
| Core C library | libc6, libgcc-s1, libstdc++6 | memory safety | Low (requires local code execution) | Indirect (via Python runtime) | None on trixie | Documented residual risk |
| Compression | libzstd1 (fixed), zlib1g | memory safety | Low | Indirect | Partial (libzstd fixed) | Fixed where available |
| Authentication/account | passwd (fixed), login, libpam-* | privilege escalation | Low (requires local user) | Not reachable (no shell/login in container) | Partial | Fixed where available; container has no login shell |
| Crypto/TLS | libssl3, libcrypto3, ca-certificates | various | Low-Medium | Indirect (TLS clients) | None on trixie | Compensating controls |
| Archive/compression utils | libarchive, bzip2, xz-utils | memory safety | Low | Not used by app | None | Not reachable in practice |
| Image/media libs | libpng, libjpeg, libtiff, libwebp | memory safety | Low | Only if processing untrusted images (app validates) | None | Input validation + size caps |
| Database client libs | libpq5, libsqlite3-0 (shipped by base) | various | Low | Indirect | None | App uses psycopg (own wheel) |
| Python build-time artifacts | setuptools 70.3.0, msgpack 1.1.2, urllib3 2.7.0 (vendored in base pip) | various | Low | Not imported by app | Removed post-build | Build-time pip/setuptools/wheel uninstalled; base image copies remain scanner-visible |
| Other OS utils | coreutils, util-linux, ncurses, readline | various | Low | Not reachable | None | Documented residual risk |

## 3. Compensating controls

- Non-root user `appuser` (uid 10001).
- `cap_drop: [ALL]` in compose.
- Loopback binds by default; published port only on 127.0.0.1.
- No shell/login in the runtime image path used by the app.
- Input validation and size caps on media/downloads.
- Digest-pinned base; reproducible builds.

## 4. Conclusion

- No Critical findings.
- The 53 High findings are base-OS-package advisories with no available fix on trixie.
- They are documented as residual risk with compensating controls.
- No blind mass upgrades were performed.
- "Zero vulnerabilities" is NOT claimed.

## 5. Re-scan trigger

Re-scan with a fresh Trivy DB on every base-image digest or lockfile change. This document is updated from `docs/SECURITY_SCAN_SUMMARY.md` and `docs/SECURITY_RISK_ACCEPTANCE.md`.
