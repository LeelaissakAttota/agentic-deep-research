"""Deterministic, additive evidence-coverage reporting for research reports.

This module does not introduce a new evaluation system. It assembles an
advisory ``report["coverage"]`` object from information the orchestrator and
the existing evaluators already compute:

* research questions from the active :class:`ResearchPlan` (or the request
  objective when no plan is available);
* evaluation gaps from :class:`ResearchState` (``last_evaluation_gaps`` and
  ``evaluation_history``) and from the analysis result;
* an evidence-coverage score from the existing
  :func:`deep_research.evaluation.offline_eval._coverage` helper;
* unverified claims from the existing :class:`ClaimVerifier` verdicts.

Everything is offline, deterministic and side-effect free. No field of an
existing report is modified or removed; the caller adds one new key and one
new Markdown section via the established ``insert_section`` helper.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import ResearchState
from deep_research.observability.redaction import redact_text

MAX_TEXT = 300
_STATUSES = ("answered", "partially_answered", "unanswered")
DEMO_STATUS = "not answered (demo)"
NO_LIVE_EVIDENCE_STATUS = "not answered (no live evidence)"
_UNVERIFIED_VERDICTS = frozenset({"unsupported", "contradicted", "no_evidence", "unverified"})


def _truncate(text: str, limit: int = MAX_TEXT) -> str:
    """Bound display length while preserving the distinguishing tail.

    Head-only truncation could render two distinct long gaps identically, so
    both ends are retained. This is display-only; identity uses the full text.
    """
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head - 1
    return text[:head].rstrip() + "…" + text[-tail:]


def _clean(value: Any, limit: int = MAX_TEXT) -> str:
    """Return a redacted, single-line, bounded string suitable for a report."""
    if not isinstance(value, str):
        return ""
    return _truncate(" ".join(redact_text(value).split()), limit)


def dedupe_gaps(values: Iterable[Any], *, limit: int = MAX_TEXT) -> list[str]:
    """De-duplicate gaps on the *full* normalized text, preserving order.

    Case-only and whitespace-only variants are treated as the same gap. Distinct
    long gaps are never collapsed by a display-length cut. When redaction makes
    otherwise-distinct gaps visually identical, a deterministic occurrence
    suffix keeps both records without exposing the original sensitive text.
    """
    result: list[str] = []
    counts: dict[str, int] = {}
    for raw in values or ():
        if not isinstance(raw, str):
            continue
        redacted = redact_text(raw)
        normalized = " ".join(redacted.split())
        if not normalized:
            continue
        key = normalized.casefold()
        if key not in counts:
            counts[key] = 1
            result.append(_truncate(normalized, limit))
        elif redacted != raw:
            counts[key] += 1
            result.append(_truncate(f"{normalized} [{counts[key]}]", limit))
        # Otherwise it is a case/whitespace-only repeat of the same gap.
    return result


def _question_key(objective: Any) -> str:
    """Full-text, redacted, whitespace-normalized identity of a research objective."""
    if not isinstance(objective, str):
        return ""
    return " ".join(redact_text(objective).split()).casefold()


def _task_evidence(state_evidence: set[str], task: Any) -> list[str]:
    """Return corroborated, de-duplicated evidence ids linked to one task."""
    ids = [str(item) for item in (task.evidence_gathered or [])]
    if state_evidence:
        ids = [item for item in ids if item in state_evidence]
    return list(dict.fromkeys(ids))


def _status_for(entry: Mapping[str, Any]) -> str:
    """Classify an aggregated objective from evidence plus task outcomes."""
    evidence = entry["evidence_ids"]
    if entry["_failed"]:
        return "partially_answered" if evidence else "unanswered"
    if entry["_completed"]:
        return "answered" if evidence else "partially_answered"
    if entry["_in_progress"]:
        return "partially_answered"
    return "unanswered"


def _aggregate_questions(state: ResearchState, plans: Sequence[ResearchPlan]) -> list[dict[str, Any]]:
    """Aggregate original objectives across every research plan deterministically.

    Plans are visited in creation order and tasks in plan order. An objective is
    identified by its *full* normalized text: the first occurrence supplies the
    display wording and its task id; later repeats merge their evidence and
    failure state into that same question instead of creating a misleading
    duplicate. Distinct objectives remain distinct records.
    """
    completed = {str(item) for item in state.completed_task_ids}
    failed = {str(item) for item in state.failed_task_ids}
    state_evidence = {str(item) for item in state.gathered_evidence}
    grouped: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for plan in plans:
        for task in plan.tasks:
            raw = task.objective if isinstance(task.objective, str) and task.objective.strip() else task.description
            key = _question_key(raw) or f"task:{task.id}"
            # A task-level link is only trusted when corroborated by the
            # authoritative gathered-evidence set (when that set is populated).
            evidence_ids = _task_evidence(state_evidence, task)
            if key not in grouped:
                grouped[key] = {
                    "id": str(task.id),
                    "text": _clean(raw) or _clean(task.description) or "Research task",
                    "status": "unanswered",
                    "evidence_ids": [],
                    "note": "",
                    "_completed": False,
                    "_failed": False,
                    "_in_progress": False,
                }
                order.append(key)
            entry = grouped[key]
            entry["evidence_ids"] = list(dict.fromkeys([*entry["evidence_ids"], *evidence_ids]))
            task_id = str(task.id)
            if task_id in failed or task.status == "failed":
                entry["_failed"] = True
                note = _clean(task.error, 160)
                if note and not entry["note"]:
                    entry["note"] = note
            elif task_id in completed or task.status == "completed":
                entry["_completed"] = True
            elif task.status == "in_progress":
                entry["_in_progress"] = True

    questions: list[dict[str, Any]] = []
    for key in order:
        entry = grouped[key]
        # A completed task id alone never proves an objective was answered:
        # real evidence must also be linked to the task and present in state.
        questions.append(
            {
                "id": entry["id"],
                "text": entry["text"],
                "status": _status_for(entry),
                "evidence_ids": entry["evidence_ids"],
                "note": entry["note"],
            }
        )
    return questions


def _fallback_question(state: ResearchState) -> list[dict[str, Any]]:
    objective = state.metadata.get("objective") if isinstance(state.metadata, dict) else None
    evidence_ids = [str(item) for item in state.gathered_evidence]
    if state.failed_task_ids or state.error:
        status = "partially_answered" if evidence_ids else "unanswered"
    elif evidence_ids and not state.last_evaluation_gaps:
        status = "answered"
    elif evidence_ids:
        status = "partially_answered"
    else:
        status = "unanswered"
    return [
        {
            "id": None,
            "text": _clean(objective) or "Research objective",
            "status": status,
            "evidence_ids": evidence_ids,
            "note": _clean(state.error, 160),
        }
    ]


def _questions(
    state: ResearchState,
    plan: ResearchPlan | None,
    plans: Sequence[ResearchPlan] | None = None,
) -> list[dict[str, Any]]:
    all_plans = list(plans) if plans else ([plan] if plan is not None else [])
    if all_plans and any(item.tasks for item in all_plans):
        return _aggregate_questions(state, all_plans)
    return _fallback_question(state)


def _gather_gaps(state: ResearchState, analysis_result: Mapping[str, Any]) -> list[str]:
    raw: list[Any] = []
    analysis_gaps = analysis_result.get("gaps")
    if isinstance(analysis_gaps, (list, tuple)):
        raw.extend(analysis_gaps)
    raw.extend(state.last_evaluation_gaps)
    for record in state.evaluation_history:
        raw.extend(record.gaps)
    return dedupe_gaps(raw)


def _evidence_coverage(
    state: ResearchState,
    report: Mapping[str, Any],
    points: list[str],
) -> dict[str, Any]:
    # Imported lazily to keep this module importable without the evaluator extras.
    from deep_research.evaluation.offline_eval import _coverage
    from deep_research.verification.fact_check import extract_claims

    content = str(report.get("content") or "")
    claims = extract_claims(content)
    score, detail = _coverage(content, claims, points)
    missed = [str(item) for item in (detail.get("missed_points") or [])]
    score_note = ""
    if not claims:
        score_note = (
            "Score is not meaningful here: the report body contains no cited claims, so the "
            "existing lexical coverage mechanism has nothing to score. It does not indicate "
            "that no research evidence exists."
        )
    return {
        "score": score,
        "basis": (
            "existing offline_eval._coverage over cited claims and research questions "
            "(deterministic lexical overlap; no new scoring system)"
        ),
        "score_note": score_note,
        "evidence_items": len(state.gathered_evidence),
        "sources_consulted": len(state.consulted_sources),
        "cited_claims": len(claims),
        "missed_points": dedupe_gaps(missed),
        "sections": detail.get("sections"),
        "sections_with_claims": detail.get("sections_with_claims"),
    }


def _unverified_claims(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    verification = report.get("verification")
    if not isinstance(verification, Mapping):
        return []
    rows = verification.get("claims") or []
    result: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        verdict = str(row.get("verdict") or "")
        if verdict in _UNVERIFIED_VERDICTS:
            citations = row.get("citations") or []
            result.append(
                {
                    "text": _clean(row.get("claim")),
                    "citations": [int(n) for n in citations if isinstance(n, int)],
                    "verdict": verdict,
                }
            )
    return result


def _limitations(state: ResearchState, report: Mapping[str, Any]) -> list[str]:
    items: list[str] = []
    reason = ""
    if isinstance(state.metadata, dict):
        reason = _clean(state.metadata.get("partial_report"), 200)
    if report.get("partial"):
        items.append("Partial report: " + (reason or "one or more research tasks did not complete."))
    if state.error:
        items.append("Run error: " + _clean(state.error, 200))
    if state.failed_task_ids:
        items.append(f"{len(state.failed_task_ids)} research task(s) failed; their objectives are unresolved.")
    items.append(
        "Coverage is computed offline from existing evaluation results using lexical term overlap; "
        "semantic-only matches may be missed."
    )
    if not isinstance(report.get("verification"), Mapping):
        items.append("Claim verification was not run for this report; unverified-claim status is unavailable.")
    return items


def build_coverage(
    state: ResearchState,
    analysis_result: Mapping[str, Any],
    report: Mapping[str, Any],
    *,
    plan: ResearchPlan | None = None,
    plans: Sequence[ResearchPlan] | None = None,
    synthetic: bool = False,
) -> dict[str, Any]:
    """Build the additive ``coverage`` object from existing state and results.

    ``synthetic=True`` (offline demo runs) re-labels every question as
    ``not answered (demo)`` with confidence 0: placeholder evidence must never
    look like a real answer. Live runs with no excerpts are labelled
    ``not answered (no live evidence)``, also with confidence 0 — without any
    demo wording. Other live/non-demo behavior is unchanged.
    """
    questions = _questions(state, plan, plans)
    gaps = _gather_gaps(state, analysis_result)
    points = [str(question["text"]) for question in questions]
    evidence = _evidence_coverage(state, report, points)
    no_live_evidence = not synthetic and analysis_result.get("analysis_mode") == "live_no_evidence"
    if synthetic:
        for question in questions:
            question["status"] = DEMO_STATUS
            question["confidence"] = 0.0
        evidence["confidence"] = 0.0
        evidence["confidence_note"] = (
            "Synthetic demo run: placeholder evidence carries no factual confidence."
        )
    elif no_live_evidence:
        for question in questions:
            question["status"] = NO_LIVE_EVIDENCE_STATUS
            question["confidence"] = 0.0
        evidence["confidence"] = 0.0
        evidence["confidence_note"] = (
            "Live run: no excerpts were retrieved, so no answer carries factual confidence."
        )
    # Missing evidence is grounded in real evaluation gaps / unresolved work.
    # The lexical "missed_points" signal stays inside evidence_coverage so a
    # citation-free offline report is not misreported as missing evidence.
    missing_evidence = list(gaps)
    counts = {status: sum(1 for q in questions if q["status"] == status) for status in _STATUSES}
    if synthetic:
        counts[DEMO_STATUS] = len(questions)
    elif no_live_evidence:
        counts[NO_LIVE_EVIDENCE_STATUS] = len(questions)
    limitations = _limitations(state, report)
    if synthetic:
        limitations.insert(0, "DEMO – synthetic data, not real research: no question has a real answer.")
    elif no_live_evidence:
        limitations.insert(0, "No live evidence was retrieved; no research question was answered.")
    return {
        "synthetic": synthetic,
        "questions": questions,
        "question_counts": counts,
        "evidence_coverage": evidence,
        "missing_evidence": missing_evidence,
        "gaps": gaps,
        "limitations": limitations,
        "unverified_claims": _unverified_claims(report),
    }


def coverage_markdown(coverage: Mapping[str, Any]) -> str:  # noqa: C901 - additive rendering branches
    """Render the advisory coverage section as Markdown."""
    counts = coverage.get("question_counts") or {}
    synthetic = coverage.get("synthetic") is True
    no_live = not synthetic and bool(counts.get(NO_LIVE_EVIDENCE_STATUS, 0))
    lines = [
        "## Evidence Coverage Report",
        "",
        (
            f"**Research questions:** {counts.get('answered', 0)} answered, "
            f"{counts.get('partially_answered', 0)} partially answered, "
            f"{counts.get('unanswered', 0)} unanswered"
            + (f", {counts.get(DEMO_STATUS, 0)} {DEMO_STATUS}" if synthetic else "")
            + (f", {counts.get(NO_LIVE_EVIDENCE_STATUS, 0)} {NO_LIVE_EVIDENCE_STATUS}" if no_live else "")
            + ". Advisory only; no existing report field is changed."
        ),
    ]
    if synthetic:
        lines += [
            "",
            "**DEMO – synthetic data, not real research:** no research question was answered "
            "with real evidence. Every question has confidence 0.",
        ]
    elif no_live:
        lines += [
            "",
            "**No live evidence:** no research question was answered with real evidence. "
            "Every question has confidence 0.",
        ]
    lines += ["", "**Questions and evidence**"]
    questions = coverage.get("questions") or []
    if questions:
        for question in questions:
            evidence_ids = ", ".join(str(item) for item in (question.get("evidence_ids") or [])) or "no linked evidence"
            confidence = ""
            if "confidence" in question:
                confidence = f" — confidence: {question['confidence']}"
            lines.append(
                f"- **[{question.get('status')}]** {question.get('text')} — evidence: {evidence_ids}{confidence}"
            )
            if question.get("note"):
                lines.append(f"  - Note: {question['note']}")
    else:
        lines.append("- No research questions were recorded for this run.")

    evidence = coverage.get("evidence_coverage") or {}
    lines += [
        "",
        "**Evidence coverage**",
        f"- Existing offline coverage score: {evidence.get('score')} (lexical overlap of cited claims against the research questions).",
        (
            f"- Evidence items gathered: {evidence.get('evidence_items', 0)}; "
            f"sources consulted: {evidence.get('sources_consulted', 0)}; "
            f"cited claims: {evidence.get('cited_claims', 0)}."
        ),
    ]
    if "confidence" in evidence:
        label = "Synthetic demo confidence" if synthetic else "Evidence confidence (live)"
        lines.append(
            f"- {label}: {evidence.get('confidence')}. {evidence.get('confidence_note', '')}".strip()
        )
    score_note = evidence.get("score_note")
    if score_note:
        lines.append(f"- {score_note}")

    # Structured fields are retained for consumers, but identical lists are
    # rendered only once. A separate subsection appears only when the evaluator
    # actually reported gaps beyond the recorded missing evidence.
    missing = list(coverage.get("missing_evidence") or [])
    gaps = list(coverage.get("gaps") or [])
    lines += ["", "**Missing evidence and evaluation gaps**"]
    rendered = missing or gaps
    if rendered:
        lines += [f"- {item}" for item in rendered]
    else:
        lines.append("- No missing evidence or evaluation gaps were identified.")
    extra_gaps = [item for item in gaps if item not in missing]
    if extra_gaps:
        lines += ["", "**Additional evaluator-reported gaps**"]
        lines += [f"- {item}" for item in extra_gaps]

    limitations = coverage.get("limitations") or []
    lines += ["", "**Limitations and uncertainty**"]
    lines += [f"- {item}" for item in limitations]

    unverified = coverage.get("unverified_claims") or []
    lines += ["", "**Unverified claims**"]
    if unverified:
        for row in unverified:
            cites = ", ".join(str(n) for n in (row.get("citations") or [])) or "none"
            lines.append(f"- {row.get('text')} (verdict: {row.get('verdict')}, cites: [{cites}])")
    else:
        lines.append("- No unverified claims were reported by claim verification.")

    return "\n".join(lines)
