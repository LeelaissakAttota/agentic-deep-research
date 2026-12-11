"""A-02 integration regression: advisory citation verification fails closed on heuristic verdicts."""

from __future__ import annotations

from typing import Any

from deep_research.verification.citation_verification import build_citation_verification
from deep_research.verification.grounding_guard import _status


def _report(method: str, verdict: str = "supported") -> dict[str, Any]:
    return {
        "content": "Solar storage improved in the field study [1].",
        "citations": [{"number": 1, "url": "https://example.test/one", "title": "Study", "excerpt": "improved"}],
        "verification": {
            "claims": [
                {
                    "claim": "Solar storage improved in the field study",
                    "citations": [1],
                    "verdict": verdict,
                    "method": method,
                }
            ]
        },
        "claim_evidence_map": {
            "claims": [
                {
                    "claim": "Solar storage improved in the field study",
                    "evidence": [{"relation": "supporting", "availability": "available"}],
                }
            ]
        },
    }


def test_heuristic_verdict_stays_unverified_in_citation_verification() -> None:
    result = build_citation_verification(_report("heuristic"))
    row = result["claims"][0]
    assert row["status"] == "unverified"
    assert any("verification method is heuristic" in reason for reason in row["reasons"])


def test_live_heuristic_verdict_stays_unverified() -> None:
    result = build_citation_verification(_report("live-heuristic"))
    assert result["claims"][0]["status"] == "unverified"


def test_llm_verdict_does_not_get_heuristic_downgrade() -> None:
    result = build_citation_verification(_report("llm:free-model"))
    reasons = result["claims"][0]["reasons"]
    assert not any("verification method" in reason for reason in reasons)


def test_grounding_status_remains_an_evidence_linkage_signal() -> None:
    """Grounding status reports evidence links; verification method is tracked separately."""
    assert _status("supported", None, False, []) == "supported"
    assert _status("supported", None, False, [{"availability": "missing"}]) == ("insufficient_evidence")
