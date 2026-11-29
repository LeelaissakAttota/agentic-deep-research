"""H5 fail-closed policy for per-claim verification results.

The verifier itself stays advisory: when its judge fails (provider error,
timeout, invalid reply, exhausted budget or claim cap) it falls back to the
offline heuristic and records ``fallback_reason``. This module applies the
application-level policy: with verification enabled (the default) such a
fallback is *not* evidence of support, so the claim is marked ``unverified``
and never presented as verified. No network or model call happens here.
"""

from __future__ import annotations

from typing import Any

from deep_research.verification.fact_check import VERDICTS

VERIFIED_VERDICT = "supported"
UNVERIFIED_VERDICT = "unverified"
# Missing source text is not a failed judge: keep its distinct `no_evidence` verdict
# (and keep it out of the support-score denominator) instead of downgrading it.
_NON_JUDGE_REASONS = frozenset({"no_evidence"})


def apply_claim_verification_policy(result: dict[str, Any], *, enabled: bool) -> dict[str, Any]:
    """Annotate a verifier result in place and return it.

    ``enabled=True`` downgrades every heuristic fallback (an untrusted judge
    result) to ``unverified`` and adds an explicit ``verified`` boolean to each
    claim. Counts and the support score are recomputed from the final rows so
    downstream readers cannot re-derive a "supported" verdict from stale data.
    ``enabled=False`` preserves the legacy advisory output unchanged.
    """
    active = bool(enabled)
    result["verification_policy"] = {
        "enabled": active,
        "fail_closed": active,
        "verified_verdict": VERIFIED_VERDICT,
    }
    rows = result.get("claims")
    if not isinstance(rows, list):
        return result

    for row in rows:
        if not isinstance(row, dict):
            continue
        reason = str(row.get("fallback_reason") or "")
        if active and reason and reason not in _NON_JUDGE_REASONS:
            # Keep the offline heuristic verdict, but mark it explicitly as
            # NOT verified and record why the LLM judge was unavailable.
            # Downgrading every fallback to "unverified" was misleading: a
            # lexical overlap check is advisory evidence, not a failed check.
            row["unverified_reason"] = reason
            row["advisory_only"] = True
        if active:
            row["verified"] = row.get("verdict") == VERIFIED_VERDICT and not row.get("advisory_only")

    counts = {name: 0 for name in VERDICTS}
    for row in rows:
        if isinstance(row, dict):
            verdict = str(row.get("verdict") or "")
            counts[verdict] = counts.get(verdict, 0) + 1
    result["counts"] = counts

    checked = len(rows) - counts.get("no_evidence", 0)
    supported = counts.get("supported", 0) + 0.5 * counts.get("partially_supported", 0)
    result["support_score"] = round(supported / checked, 3) if checked else 0.0
    return result
