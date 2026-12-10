# Security risk acceptance — 53 High image findings (2026-11-25)

**Decision owner:** delegated by the repository owner to the agent on 2026-11-25 ("according to the project you can take the decision").
**Decision:** **ACCEPT with compensating controls, time-bounded.** Do not claim a vulnerability-free image.

## Evidence behind the decision

| Option evaluated | Critical | High | Outcome |
|---|---:|---:|---|
| Original bookworm base (`python:3.13-slim`) | 0 | 56 | Historical baseline |
| Distroless trial (`Dockerfile.distroless`, archived, unsupported) | 2 | 119 | Rejected — clearly worse |
| Current trixie base (`python:3.13-slim-trixie`, digest-pinned) + pip build-artifact removal | 0 | 53 | **Adopted** |

Scans used Trivy 0.76.2 with a fresh DB and `--scanners vuln --severity CRITICAL,HIGH`.
The image was built with `docker build` and smoke-tested: `/health`, `/ready`, `/version`
returned 200 and the runtime user was uid 10001. Full evidence:
`docs/SECURITY_SCAN_SUMMARY.md` and `docs/DEPLOYMENT.md` §11.

## Why acceptance rather than further remediation

- All 53 remaining High findings are Debian OS-package advisories with **no upstream fixed
  version** on the pinned base image. There is no package upgrade that resolves them.
- The two alternatives actually tested (distroless, trixie; distroless is archived, unsupported) did not remove them; distroless introduced Critical findings and trixie reduced the count only after build-time pip artifacts were removed.
- The application is **offline-first**, runs as a non-root user, drops all Linux capabilities,
  has `no-new-privileges`, bounded pids, and publishes ports on `127.0.0.1` only. These
  materially reduce exploitability of OS-package findings.
- No finding was suppressed, hidden or manually downgraded to improve the score.

## Compensating controls (verified in this tree)

- Non-root runtime `appuser`, uid 10001 (`Dockerfile`).
- Compose `api`: `cap_drop: [ALL]`, `no-new-privileges: true`, `pids_limit: 256`.
- All compose host ports bound to `127.0.0.1`.
- `DEEP_RESEARCH_RESEARCH_MODE=offline` default; no provider keys in the image or `.env.example`.
- CI lock check, Ruff, MyPy and 1,798 passing offline tests on the committed tree.

## Conditions of acceptance

1. Re-scan with a fresh Trivy DB on **every** base-image digest or lockfile change.
2. Re-open this decision if any High finding gains an upstream fix, or if the service is
   ever published on a public interface without a TLS/reverse-proxy boundary.
3. Never describe the image as "zero CVEs" or "fully vulnerability-free" in docs, README,
   dashboard, release notes or interview material. The honest status line is
   `28/28 tasks implemented · 53 High CVEs documented`.
4. This acceptance expires at the next base-image/dependency refresh; it is not permanent.

**Status:** CLOSED as an accepted, documented risk. Not a claim of remediation.
