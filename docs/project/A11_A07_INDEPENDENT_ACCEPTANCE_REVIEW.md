# Independent A-11 + A-07 Code-Level Acceptance Review

Date: 2026-12-02 · Reviewer role: independent Senior Architect / Security Reviewer / QA Auditor · Read-only.

## 1. Executive verdict

**BLOCKED.** A confirmed security bypass in the A-11 production-only audit path can silently skip a Critical transitive dependency finding. A-11 security acceptance cannot be granted. A-07 implementation is acceptable with limitations. No fixes were applied during this review.

## 2. Ground-truth repository status

- Canonical root verified: `C:/Users/leela/Desktop/My Projects/agentic-deep-research`.
- Integration worktree `.worktrees/adr-completion-integration`, branch `adr-completion-integration`, HEAD `e6d78cc`.
- Main: clean at `e6d78cc` (pre-existing untracked `docs/project/PHASE4_*` files preserved).
- 8 worktrees preserved. No staging/commit/push/PR/merge/tag/deploy.
- A-08 report and raw JSON evidence present and intact.
- `av>=12.0,<16` unchanged. PR #29 unmerged (no action taken).

## 3. A-11 review results

### Implemented correctly (verified by source + targeted execution)
- Severity policy: Critical/High block; Medium/Low report; Unknown fails closed.
- Scanner-error field is distinguished from findings; malformed JSON exits 2.
- Mandatory CI: `dependency-audit` runs on PR and main; no conditional skip; pinned `pip-audit==2.9.0`; no `|| true`; evidence upload with `if: always()`.
- A-08 interpretation against the authoritative raw JSON: 237 records, 105 advisories, 0 Critical, 53 High records, 13 unique High advisories, 0 fix-available High, CVE-2026-124709 present, CVE-2026-85091 absent — matches the A-08 report.
- Exception fields, 180-day cap, expiry, wildcard rejection, Critical non-waivable are implemented for well-formed string input.

### Confirmed findings
| ID | Severity | Location | Issue | Impact |
|---|---|---|---|---|
| A11-F1 | **BLOCKER** | `scripts/check_dependency_policy.py::evaluate_audit` + `main` (`--production-only`) | Audit filter uses only direct dependency names from `pyproject.toml`. A vulnerable transitive dependency (e.g. `urllib3`) is excluded from the report even when shipped in the production artifact. Probe: a CRITICAL `urllib3` finding was not in `d.blocking` while a direct `pydantic` finding was. | False green release; contradicts A-11.2 "classify transitive dependencies" and A-11.3 "do not treat transitive as harmless". |
| A11-F2 | HIGH | `validate_exception` | `str(None)` yields `"None"`, so null `owner`, `reviewer`, and `evidence_ref` pass validation. Probe returned `(True, [])`. | Unowned, unreviewed, untraceable waivers. |
| A11-F3 | HIGH | `load_exceptions` / `evaluate_audit` | `affected_version` is required but never matched against the finding's version. Probe: exception for `pkg 1.0` waived the same CVE in `pkg 9.9`. | Over-broad waivers hide future/other-version findings. |
| A11-F4 | MEDIUM | `interpret_a08` | Empty/missing scan evidence returns all-zero "clean" summary with exit 0. | Misleading clean result if used as sole gate. |
| A11-F5 | MEDIUM | `.github/workflows/quality.yml::release-audit` | Digest gate is `workflow_dispatch`-only and its High-finding step is hardcoded `exit 1`; it is not connected to any actual release workflow (only `quality.yml` exists). | Must not be described as a mandatory release gate; it is a manual pre-flight check. |
| A11-F6 | LOW | `load_exceptions` | Duplicate exception keys silently overwrite earlier entries. | Ambiguous audit trail. |

## 4. A-07 review results

- Inventory in `docs/project/OPTIONAL_FEATURE_CI_COVERAGE.md` covers 12 features; all extras (`test, dashboard, export, rag, media, ocr, s3, memory, queue, tracing, graph`) exist in `pyproject.toml`.
- `optional-features` job installs all extras, asserts package availability via `find_spec` (fails, not skips), runs meaningful RAG/media/OCR/dashboard/export/memory/queue/tracing/graph/storage test modules, matrix 3.12/3.13, `ADR_REQUIRE_PG=1` preserved.
- `validate` remains 3.11/3.12/3.13. No SQLite found in `src/`.
- Targeted A-07 tests passed (22 with A-11 tests).
- Limitation: 3.13 native-wheel compatibility for all extras and live external-service tests were not independently verified in this environment.

## 5. Cross-project regression review

- F1–F3 provider adapters, F4 unsupported-subscription documentation, F5 exact-retrieval policy, F6 ArtifactStore, F7 tenant/RLS/restricted-role/jobs, F8 media pipeline remain present; no A-11/A-07 edits touched their source.
- F9 remains not started and blocked.
- PyAV constraint, credentials policy, provider spending/consent policy unchanged.
- Cross-project observation: `tests/unit/test_tenancy.py` uses in-memory SQLite for model unit tests (not persistence); noted as pre-existing deviation from the strict "no SQLite" wording, outside A-11/A-07 scope.

## 6. Test evidence

- Independently executed: `pytest -q tests/unit/test_dependency_gate.py tests/unit/test_optional_features.py tests/unit/test_quality_workflow.py` → **22 passed** in 1.48s.
- Reported consolidated validation (not repeated here): 2139 passed, 9 skipped; Ruff clean; MyPy clean (205 files); migrations 0001–0005 applied.
- Targeted probes (read-only) confirmed A11-F1/F2/F3/F4.

## 7. Unverified claims

- Full suite 2139/9 and MyPy/Ruff results are reported by the implementation owner; not independently re-executed (per review restrictions).
- Live OIDC, live provider APIs, real OCR/ffmpeg/Neo4j/Redis/S3 services not verified.

## 8. Acceptance decision

- **A-11 implementation acceptance:** PASS WITH LIMITATIONS
- **A-11 security acceptance:** **BLOCKED** (A11-F1 transitive Critical bypass; F2/F3 waiver weaknesses)
- **A-07 implementation acceptance:** PASS WITH LIMITATIONS
- **A-07 CI acceptance:** PASS WITH LIMITATIONS (3.13 compatibility unverified)
- **Overall A-11/A-07 acceptance:** **BLOCKED**

Required corrective action before acceptance: fix transitive-dependency classification to use the resolved lockfile production artifact; reject null owner/reviewer/evidence_ref; enforce `affected_version` matching; make A-08 evidence-absence fail; and accurately label `release-audit` as a manual pre-flight check unless connected to a release workflow.

No fixes were applied. Stop and await owner instruction.
