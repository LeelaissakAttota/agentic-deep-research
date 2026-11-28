"""P5-05: deterministic, separately assertable research-quality dimensions.

Reuses existing report artifacts (coverage, claim-evidence map, grounding,
verification, citations). Emits individually assertable dimensions with a
documented rubric and supporting identifiers — no vague overall score.
Pure, offline, no new dependency.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

SCHEMA_VERSION = "1.0"
TASK_ID = "P5-05"
LEVELS = ("high", "medium", "low", "unknown")

RUBRIC = {
    "completeness": (
        "high when unanswered questions are 0; medium when some are answered; "
        "low when all are unanswered; unknown when no questions were recorded."
    ),
    "evidence_strength": (
        "high when most mapped claims have supporting evidence; medium when some do; "
        "low when none do; unknown when no mapping exists."
    ),
    "source_diversity": (
        "high when 3+ distinct source hosts are cited; medium for 2; low for 1; "
        "unknown when no citations exist."
    ),
    "unsupported_claims": (
        "low when any claim is flagged; medium when verification is partial; "
        "high when none are flagged."
    ),
    "reasoning_quality": (
        "high when a critic assessment reports no weak claims; medium when weaknesses are advisory; "
        "low when contradicted claims are present; unknown when no critic data exists."
    ),
}


def _mapping(value: Any) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _hosts(report: Mapping[str, Any]) -> list[str]:
    hosts: list[str] = []
    for citation in _rows(report.get("citations")):
        url = citation.get("url")
        if not isinstance(url, str) or "://" not in url:
            continue
        host = url.split("://", 1)[1].split("/", 1)[0].lower()
        if host and host not in hosts:
            hosts.append(host)
    return hosts


def _dimension(name: str, level: str, reason: str, evidence: list[str]) -> dict[str, Any]:
    return {"name": name, "level": level, "reason": reason,
            "evidence": evidence[:20], "rubric": RUBRIC[name]}


def build_quality_evaluation(report: Mapping[str, Any]) -> dict[str, Any]:
    """Return an additive ``quality_evaluation`` object for the report."""
    report = report if isinstance(report, Mapping) else {}
    dimensions: list[dict[str, Any]] = []

    # An empty report has nothing to assess. Without this guard, late-built
    # advisory artifacts (a default coverage question or an empty critic list)
    # would invent quality signals for a report that contains no research.
    if (not _rows(report.get("claims")) and not _rows(report.get("citations"))
            and not isinstance(report.get("verification"), Mapping)):
        unknown = [_dimension(name, "unknown", "no research content was available", []) for name in RUBRIC]
        return {
            "schema_version": SCHEMA_VERSION,
            "task": TASK_ID,
            "advisory": True,
            "blocking": False,
            "rubric": RUBRIC,
            "dimensions": unknown,
            "unsupported_claim_ids": [],
            "summary": {item["name"]: item["level"] for item in unknown},
        }

    coverage = _mapping(report.get("coverage")) or {}
    questions = _rows(coverage.get("questions"))
    if questions:
        answered = sum(1 for q in questions if q.get("status") == "answered")
        level = "high" if answered == len(questions) else "medium" if answered else "low"
        reason = f"{answered}/{len(questions)} research questions answered"
        if coverage.get("synthetic") is True:
            reason += " with real evidence (synthetic demo)"
        # Coverage stores question text in "text"; older fixtures use "question".
        texts = [str(q.get("text") or q.get("question")) for q in questions if q.get("text") or q.get("question")]
    else:
        level, reason, texts = "unknown", "no research questions were recorded", []
    dimensions.append(_dimension("completeness", level, reason, texts))

    mapping = _mapping(report.get("claim_evidence_map")) or {}
    mapped = _rows(mapping.get("claims"))
    if mapped:
        with_support = sum(1 for row in mapped if any(
            e.get("evidence_id") and e.get("relation") == "supporting"
            for e in _rows(row.get("evidence"))))
        level = "high" if with_support == len(mapped) else "medium" if with_support else "low"
        reason = f"{with_support}/{len(mapped)} mapped claims have supporting evidence"
    else:
        level, reason = "unknown", "no claim-evidence mapping was available"
    dimensions.append(_dimension("evidence_strength", level, reason,
                                 [str(row.get("claim_id")) for row in mapped if row.get("claim_id")]))

    hosts = _hosts(report)
    if hosts:
        level = "high" if len(hosts) >= 3 else "medium" if len(hosts) == 2 else "low"
        reason = f"{len(hosts)} distinct cited source host(s)"
    else:
        level, reason = "unknown", "no cited source hosts were available"
    dimensions.append(_dimension("source_diversity", level, reason, hosts))

    grounding = _mapping(report.get("grounding")) or {}
    flagged = [str(row.get("claim_id") or row.get("claim_text"))
               for row in _rows(grounding.get("claims"))
               if row.get("mitigation") in ("flag", "drop")]
    verification = _mapping(report.get("verification")) or {}
    verdicts = _rows(verification.get("claims"))
    if flagged:
        level, reason = "low", f"{len(flagged)} claim(s) flagged as unsupported or contradicted"
    elif verdicts:
        level, reason = "medium", f"{len(verdicts)} claim(s) verified without grounding flags"
    else:
        level, reason = "unknown", "no claim verification was available"
    dimensions.append(_dimension("unsupported_claims", level, reason, flagged))

    critic = _mapping(report.get("critic")) or {}
    weak: list[Mapping[str, Any]] = []
    if critic:
        weak = _rows(critic.get("weakest_claims"))
        contradicted = sum(1 for row in weak if row.get("status") == "CONTRADICTED")
        level = "low" if contradicted else "medium" if weak else "high"
        reason = (f"{contradicted} contradicted and {len(weak)} weakened claim(s) in advisory critique"
                  if weak else "advisory critique found no weakened claims")
    else:
        level, reason = "unknown", "no advisory critique was available"
    dimensions.append(_dimension("reasoning_quality", level, reason,
                                 [str(row.get("claim_id")) for row in weak if row.get("claim_id")]))

    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "rubric": RUBRIC,
        "dimensions": dimensions,
        "unsupported_claim_ids": flagged,
        "summary": {d["name"]: d["level"] for d in dimensions},
    }


def quality_evaluation_markdown(result: Mapping[str, Any]) -> str:
    """Render the structured dimensions as one advisory Markdown section."""
    lines = ["## Research Quality Evaluation (Advisory)", "",
             "Separate, independently assertable dimensions; no overall score is emitted.", ""]
    for row in _rows(result.get("dimensions")):
        lines.append(f"- **{row.get('name')}:** {row.get('level')} — {row.get('reason')}")
    lines.append("")
    lines.append(f"Unsupported claims flagged: {len(result.get('unsupported_claim_ids') or [])}.")
    return "\n".join(lines)
