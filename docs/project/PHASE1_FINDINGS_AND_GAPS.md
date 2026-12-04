# Phase 1 Findings and Gaps

## BLOCKER

1. **F7 multi-tenant security not designed to implementation depth.** No tenant model, RLS, app role, pool reset, or cross-tenant tests. RLS alone insufficient. Required: migration plan, RLS policies + FORCE RLS, non-superuser role, `SET LOCAL` context, pool reset verification, app-level authorization, cross-tenant test suite. Blocks SaaS claims.

## HIGH

2. **F1–F3 paid usage policy undefined.** Free-first policy conflicts with paid API support. Need explicit owner decision on paid usage, cost controls, consent, and per-tenant credentials. SDKs must be optional deps.
3. **F5 HNSW no recall evidence.** No benchmark dataset, no recall@k measurement, no migration/rollback. Must not default-activate without evidence.
4. **F9 scheduled without F7 verification.** SaaS deployment cannot be validated without tenant isolation. Sequence correction required.
5. **F8 real-engine verification gap.** OCR/video/STT unverified in CI; must be honestly classified (implemented but needs validation).

## MEDIUM

6. **F4 subscription access unverified.** No official path confirmed; must remain documented as unsupported until evidence.
7. **F6 NAS no mounted-volume test strategy.** Need NFS/SMB test approach (may be env-gated).
8. **Provider capability matrix per model not specified.** Streaming/structured-output support varies by model; must be declared, not assumed.
9. **F8 async job orchestration incomplete.** Resource limits partially present; cancellation/retry states need design.

## LOW / INFORMATIONAL

10. **Unused mypy override sections** (botocore/networkx/yt_dlp/faster_whisper) — cosmetic.
11. **README test count staleness** — addressed in final validation.
12. **Docker 53 High base-OS findings** — documented residual risk.

## Required corrections before implementation

- Add F7 security implementation plan with RLS, role, pool reset, tests.
- Gate F8 and F9 behind F7/provider foundations in the sequence.
- Define paid-usage policy and consent for F1–F3.
- Define HNSW benchmark dataset, recall target, rollback.
- Define NAS mounted-volume test strategy.
- Per-model capability declaration in provider adapters.
