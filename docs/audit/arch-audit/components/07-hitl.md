# Component 7 — HITL: Human approval gates

Scope: box copy, not laptop.

| Part | Modules | Behaviour | Status | Wired? | Tests | Class |
|---|---|---|---|---|---|---|
| Gate protocol | `core/orchestration/step_gate.py:10-20` (`GateOutcome`, `StepGate.before/after`) | orchestrator calls the gate before each step | EXISTS-COMPLETE | YES | `test_step_approval.py`, `test_step_approval_edge_cases.py` | VERIFIED |
| Control-plane gate | `control/runtime.py:360` `ControlRun.gate`; statuses `WAITING_APPROVAL`/`PENDING_APPROVAL` (`:39,49`); risk classes (`control/risk.py`); `auto_approve_low_risk`; routes approve/reject/retry `control/api.py:237-249`, `/control/approvals` `:279` | blocks the worker thread (`_cond.wait(timeout=0.5)` loop `:366,390`) until an operator decides | EXISTS-COMPLETE | YES (control API + dashboard `page_new:730`) | `test_control_api.py`, `test_control_failed_result.py` | VERIFIED |
| Direct-API gate | `api/research_service.py:395` `HumanApprovalGate`, `_effective_step_gate` `:645-658`, setting `agent_human_approval_enabled` (default False, `core/config.py:159-164`) | opt-in callback gate for `ResearchApplication.submit` | EXISTS (opt-in) | YES | `test_step_approval*.py` | VERIFIED |
| Approval audit | `control/runtime.py:194-204` append-only JSONL | file, not PostgreSQL | EXISTS | YES | — | VERIFIED |

## Gaps
1. **Approval state is in memory** (`control/runtime.py:525`, max 50 runs). A restart loses pending approvals and the run. Not in PostgreSQL. HIGH for "HITL workflow reliability".
2. Public research API has **no approval endpoints**. HITL works only through the control API/dashboard (single operator, `control:admin`), with no tenant binding.
3. No approval timeout/expiry policy found other than the wait loop (`rg timeout control/runtime.py` shows only condition waits). NOT VERIFIED beyond static search.
4. Approver identity is the self-asserted `X-Operator` (S-09).
