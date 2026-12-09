# FV-17 Part A — Dependency + Container Security Audit (analysis only)

**Status:** ✅ Phase 1–5 completed as analysis. ⏳ All owner decisions remain blank/unapproved. No code, `Dockerfile`, `pyproject.toml` or `uv.lock` change was made; no new container build, image/volume deletion, scan, full pytest run or pytest lock was taken.

- **Base ref (verified):** `7f273f185f58814382707d51a8a14201e9137c51` (`git cat-file -t` → `commit`).
- **Worktree:** `.worktrees/fv-17-dep-audit`, branch `fv-17-dep-audit`, HEAD = base ref.
- **Ownership observed:** only `docs/security/**` (this report, the remediation plan and `findings/**`) was edited. Raw scan evidence under `internal-docs/security-scans/` was read, never written.

---

## 1. Phase 1 — Inventory: where the "53 High" claim comes from

### 1.1 Authoritative raw evidence and scanner metadata

| Item | Value | Evidence |
|---|---|---|
| Scanner | **Trivy 0.76.2** (`aquasec/trivy:0.76.2`, image digest `sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb`) | raw JSON `Trivy.Version`; `docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT_2026-12-02.md` §5 |
| Vulnerability DB | `mirror.gcr.io/aquasec/trivy-db:2`, download started `2026-12-02T14:39:41Z`, downloaded `2026-12-02T14:41:52Z` | A-08 2026-12-02 §5 |
| Scan date (fresh) | `CreatedAt = 2026-12-02T14:42:16.756386567Z`; detection `14:42:16Z`, Debian 13.8, 87 OS packages, 3 language files | raw JSON header; A-08 §5 |
| Scan date (historical 53) | `2026-11-30T18:58:35.406199833Z` (`trivy_after.json`, temp evidence) | A-08 2026-12-02 §2 |
| Image name / tag | `adr-f05-after:remediated` | A-08 §4; `docs/SECURITY_SCAN_SUMMARY.md` §2026-12-01 |
| Image manifest digest (scanned) | `sha256:f7ffadecd71ae5bb0be6895686f4de38e7b9b2193680f51955277b98f3dfbdbc` (`ArtifactName` **and** `ImageID` in raw JSON) | raw JSON; verified by `docker image inspect` in A-08 §4 |
| Report artifact ID | `sha256:09d9186d14123006fb473859d074051d3f56ec1bff79d520f6d3f7261c08e264` | raw JSON `ArtifactID` |
| Base image | `python:3.13-slim-trixie@sha256:7249d5587b78209a006dc4a3b5340678f84ea729239193aa559962cd8c1fce50` — `Dockerfile:5` | `Dockerfile`, A-08 §4 |
| OS in image | Debian 13.8 (`trixie`) | raw JSON `Metadata.OS` |
| Raw JSON in this worktree | `internal-docs/security-scans/trivy_2026-12-02_adr-f05-after_remediated_f7ffadec_native.json` (2,015,762 bytes, UTF-8, native `--output`, exit 0) | read-only parse in this audit |

**Claim chain (documentary, not fabricated):** `SECURITY_SCAN_SUMMARY.md:54` (2026-11-25 trixie reassessment: 0 Critical / 53 High) → `SECURITY_DOCKER_REASSESSMENT.md:9-11` (53 High, `libzstd1`/`passwd` fixes 54→53) → `SECURITY_RISK_ACCEPTANCE.md` (accepted with compensating controls) → `docs/A08_TRIVY_HIGH_FINDINGS_SECURITY_ASSESSMENT_2026-12-02.md` (fresh 2026-12-02 scan independently reproduces 53) → `.github/workflows/quality.yml:286-290` (`release-audit` echoes "53 High findings"). The raw JSON is the only per-finding source; the older "56 High" scan (`phase2_trivy_final.json`, 2026-11-22, Bookworm-era, 18 advisories/25 packages including 5 Python build-layer artifacts) is a **different image** and is **not present** in this worktree at the base ref — it must not be presented as the current 53.

### 1.2 Exact counts parsed from the raw JSON (recomputed, not quoted from docs)

- Total High **finding records: 53**; unique High advisories: **13**; unique packages: **21**.
- High with a `FixedVersion`: **0**. Scanner status: `affected` **46**, `fix_deferred` **7**.
- All 53 targets are the same Debian OS target; **0** Python build-layer High records (those existed only in the older 56-finding scan).
- Advisory → record counts: CVE-2026-76642 / 78408 / 78409 / 78410 = 9 each (util-linux family, 9 packages); CVE-2025-69720 = 4 (ncurses family); CVE-2026-107494 and CVE-2026-124709 = 3 each (OpenSSL family, `fix_deferred`); CVE-2026-119373/119374/119379 = 1 each (`libsqlite3-0`); CVE-2026-16742 = 2 (`libsystemd0`, `libudev1`); CVE-2026-54369 = 1 (`libacl1`); CVE-2026-9538 = 1 (`perl-base`, `fix_deferred`). Sum = 53.
- Two OS layer DiffIDs appear: `sha256:54ae9782e24f4ab…` (Debian base layer; most records) and `sha256:4a70c909e606e9b4…` (ncurses apt layer). Per-record layer digests are in the register.
- Docker Scout 1.25.0 reported "109 total findings" in `docs/SECURITY_SCAN_SUMMARY.md:28`; no raw Scout output is retained, so this is **documented-only** evidence and is not used for per-finding classification.

### 1.3 Local scan decision

`trivy` and `grype` are **not installed** (`Get-Command` → NOT FOUND); Docker CLI 29.8.2 and **Docker Scout v1.25.0** are installed (probed in this session). The instruction to build locally (`adr-audit:local`) and scan applies only **when no scanner output exists**. Authoritative Trivy raw JSON already exists (§1.1), so Phase 1 does **not** require a local `docker build` / re-scan; none was performed, no image was built/tagged/deleted, and **no DEP REQUEST for a scanner is needed**. A fresh re-scan is proposed (Phase 3) but requires owner authorization for tooling/leadership.

### 1.4 Python dependencies (direct, transitive, extras) and CI evidence

- Direct runtime dependencies (14): `alembic`, `defusedxml`, `fastapi`, `httpx`, `pillow`, `psycopg`, `pydantic`, `pydantic-settings`, `pypdf`, `pyyaml`, `sqlalchemy`, `structlog`, `uvicorn`, `youtube-transcript-api`.
- Optional extras (12 groups, one empty): `dashboard`, `export`, `ocr`, `memory`, `queue`, `postgres` (`[]`), `s3`, `tracing`, `rag`, `media`, `graph`, `test`.
- `uv.lock`: 187 locked package entries across all groups. CI production closure: **35 packages** (transitive included, `uv export --frozen --no-dev --no-emit-project`). Local `uv sync --frozen --extra test` installed 50 packages including the project.
- CI dependency-audit job, latest run **47664872567** (main push `f9d30f9`, `2026-12-06T15:06:36Z`, job `146130444855`, success in 23s; `release-audit` skipped as manual-only): `pip-audit==2.9.0` → **"No known vulnerabilities found"**; policy gate → `Blocking: 0 | Unknown: 0 | Warned: 0 | Exceptions used: 0 | PASS`; evidence artifact `dependency-audit-evidence` (ID 15993906790).
- **Evidence caveat:** that CI run is on `main` HEAD `f9d30f9`, which is ahead of this audit's base ref `7f273f1`. It is read-only evidence for the current dependency policy, not a claim that this exact base SHA was re-audited in CI.

---

## 2. Phase 2 — Per-finding register and classification counts

Machine-readable register (one row per finding record, 53 rows):

- `docs/security/findings/container_high_findings_register.csv`
- `docs/security/findings/container_high_findings_register.json`

Fields: `finding_id`, `advisory_id`, `package`, `installed_version`, `fixed_version`, `severity`, `cvss_evidence`, `cwe`, `scanner_status`, `fix_status`, `layer_diffid`, `target_digest`, `present_at_runtime`, `reachable_by_adr_code`, `class`, `exploitability_evidence`, `remediation_options`, `compatibility_risk`, `primary_url`, `evidence_ref`.

| Class / disposition | Records | Meaning |
|---|---:|---|
| Confirmed applicable | **0** | No runtime PoC or execution trace exists in the evidence; presence in an image is not proof of exploitation. |
| Potentially applicable | **6** | CVE-2026-107494 and CVE-2026-124709 in `libssl3t64`/`openssl`/`openssl-provider-legacy`: `AV:N/AC:L/PR:N/UI:N`, indirect TLS reachability via HTTP clients; `fix_deferred`. |
| Not applicable (with evidence) | **46** | util-linux (36), ncurses (4), libsqlite3-0 (3), systemd libs (2), libacl1 (1): local/UI vectors, no ADR call path, headless non-root container, or banned dependency. |
| Fix available | **0** | Every High record has `FixedVersion = null` in the raw JSON. |
| Upgrade blocked | **0** as primary class; **7 cross-cutting** | All 7 `fix_deferred` records (6 OpenSSL + 1 perl) have no upstream fix; tracked in `fix_status = no_upstream_fix_fix_deferred`. |
| Needs investigation | **1** | CVE-2026-9538 (`perl-base`, `fix_deferred`, `AV:N` but no ADR invocation path found). |

Presence vs reachability: **all 53 are shipped in the final image's Debian OS layers** (`present_at_runtime = Yes`), but **none has a demonstrated ADR code path**; the six OpenSSL records are the only ones with a network attack vector and are therefore the only "potentially applicable" set. No finding is dismissed merely for being transitive, and no false positive is declared.

---

## 3. Phase 3 — Proposed remediation plan

See `docs/security/CONTAINER_FINDINGS_REMEDIATION.md`. Nothing in that plan has been applied; all owner decision fields are blank.

---

## 4. Phase 4 — Python audit

| Area | Finding | Evidence / caveat |
|---|---|---|
| Advisories | 0 known Python vulnerabilities in the production closure | CI run 47664872567 `pip-audit==2.9.0`: "No known vulnerabilities found"; policy PASS. No local pip-audit was run (would need a live advisory service); historical `pip-audit 2.10.1` → 0 is documented in `SECURITY_SCAN_SUMMARY.md:10-12`. |
| Constraint issues | `av>=12.0,<16` is **preserved and must stay** | `pyproject.toml:84`; PyAV 16 removes `av.open(metadata_errors=...)` used by faster-whisper 1.2; PR #29 unmerged (`A08` §15). |
| Constraint issues | `memory` extra still declares `chromadb>=0.5` although the project goal forbids chromadb | `pyproject.toml:60`. **Not changed** — dependency edits are out of this part's ownership. **CROSS-SESSION REQUEST** for owner decision.
| Constraint issues | `requires-python = ">=3.11,<3.14"`; build requires `setuptools>=61.0`, `wheel` (build-layer only; pip/setuptools/wheel are uninstalled in the image) | `pyproject.toml:2,10`; `Dockerfile:35-37`. |
| Lock consistency | Consistent | Local `uv lock --check --offline` → exit 0 (`Resolved 187 packages in 51ms`); CI `validate` runs the same check. `uv.lock` was not modified. |
| Unused deps (heuristic) | 7 declared deps have no static `import` in `src/`: `alembic` (CLI/config), `psycopg` (used via SQLAlchemy URL/dialect, not a direct import), and dev tools `mypy`, `pytest`, `pytest-asyncio`, `ruff`, `fakeredis` | Heuristic only; no removal proposed. `pyyaml` maps to `import yaml` and is used. |
| Licenses | All resolvable installed distributions carried license metadata; dominant: MIT (26), BSD-3-Clause (10), Apache-2.0 (4), LGPL-3.0-only (2), MPL-2.0 (1), plus single occurrences of others | Checked installed dist metadata from the frozen sync, not all 187 lock entries; "where practical" qualifier applies. No restrictive/UNKNOWN licence was found in that set. |

---

## 5. Phase 5 — Release gate policy draft (proposal only; owner decisions BLANK)

| Dimension | Proposed rule |
|---|---|
| Critical | Always blocking; no automatic waiver. |
| High | Blocking if (a) reachable from application code, (b) in a runtime-required package, (c) has an available fix not applied, or (d) lacks a valid unexpired exception. The 53 OS-package High records are **not auto-blocking only if** reachability evidence is recorded and a specific exception exists; there is currently **no** Trivy gate or exception record for them. |
| Medium / Low | Report and track; non-blocking. Unknown severity fails closed (blocking). |
| Exception evidence | Required fields: `id`, `package`, `affected_version`, `severity`, `technical_justification`, `business_justification`, `owner`, `reviewer`, `approval_date`, `expires` (max 180 days), `mitigation`, `evidence_ref`. Exact/PEP 440 version match only; no wildcards or blanket waivers; duplicates rejected; expired or incomplete exceptions become blocking. |
| Approver | Security owner named by the repository owner. **Owner decision:** ` ` (blank). |
| Review cadence | Re-scan with a fresh DB on every base-image digest or lockfile change; review every exception at least quarterly and before expiry; expire no later than 180 days. |
| Evidence retention | Archive scanner version, DB timestamp, exact command, image digest, raw JSON and exit code with each PR/main/release run. |
| Automatic release enforcement | NOT IMPLEMENTED: no release/publish workflow exists; `release-audit` is a manual `workflow_dispatch` pre-flight only. Do not describe it as a mandatory release gate. |
| Owner decision fields | All blank pending owner approval (see remediation plan). |

---

## 6. Evidence vs assumption (honesty ledger)

| Claim | Status |
|---|---|
| 53 High records / 13 advisories / 21 packages / 0 with fix | **EVIDENCE** — recomputed from raw JSON in this worktree. |
| Scanner, DB, date, image name/digest, base image | **EVIDENCE** — raw JSON header + `Dockerfile:5` + A-08 report. |
| CI pip-audit 0 findings, policy PASS | **EVIDENCE** — read-only `gh run view --job` log, run 47664872567 (commit `f9d30f9`). |
| "Not applicable" / "potentially applicable" | **ASSUMPTION (inference)** — CVSS vectors, package presence, Dockerfile/compose controls and static review; no runtime PoC or layer execution trace was produced. |
| 46 `affected` + 7 `fix_deferred` | **EVIDENCE** — raw JSON `Status` field. |
| Distroless 2 Critical / 119 High; older 56-finding scan | **DOCUMENTED EVIDENCE** — historical docs (archived, unsupported); raw JSON for neither is present in this worktree. |
| No local Trivy/Grype scan, no image build, no full pytest | **EVIDENCE** — tool probes (Docker Scout v1.25.0 present; Trivy/Grype absent) and command history in this session. |

## 7. Requests and delivery

- **DEP REQUEST:** none for Part A (scanner output already exists; no local scanner needed).
- **CROSS-SESSION REQUEST:** owner decision required on (1) `chromadb>=0.5` in the `memory` extra vs the no-chromadb project goal — dependency edit is outside this part's ownership; (2) any Trivy CI gate or base-digest change (CI/Dockerfile ownership); (3) exception approvals.
- **Not run:** full pytest (docs-only part), any DB test, any container build/scan. No lock was taken.
- **No Git delivery:** no `add`/`commit`/`push`/`PR`/`merge`/`tag`; no stash/reset/clean/rebase/amend/force; no worktree, branch, container, image, volume, folder or data deletion.
