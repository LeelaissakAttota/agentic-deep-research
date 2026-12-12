"""Read-only trust panels for the dashboard.

Every figure is taken from a saved run, a report object, process settings, or a
generated test-count file. Missing data is reported as ``not available`` or
``not recorded``. Secret-like strings (tokens, API keys, database URLs) are
redacted before a value can be shown.
"""

from __future__ import annotations

import html
import json
import os
import re
from datetime import datetime
from pathlib import Path
from collections.abc import Sequence
from typing import Any, Mapping
from urllib.parse import urlsplit, urlunsplit

from deep_research.dashboard.core import NOT_RECORDED, STAGES, fmt_duration, local_time, report_of

NOT_AVAILABLE = "not available"
OFFLINE_NOTICE = "Claims are not AI-verified."

_DB_URL_RE = re.compile(r"(?i)\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|mariadb|redis|mongodb(?:\+srv)?|amqp|amqps)://\S+")
_USERINFO_RE = re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://)[^\s/@]*:[^\s/@]*@")
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{8,}")
_KEY_RE = re.compile(r"\b(?:sk-(?:or|proj|ant|live|test)?-?|ghp_|github_pat_|xox[baprs]-)[A-Za-z0-9._\-]{6,}")
_QUERY_SECRET_RE = re.compile(r"(?i)([?&](?:token|api[_-]?key|key|secret|password|signature|sig)=)[^&\s#]+")
_INLINE_SECRET_RE = re.compile(r"(?i)\b((?:token|api[_-]?key|password|passwd|secret|signature|sig)\s*[=:]\s*)\S+")
_ASSIGNMENT_RE = re.compile(
    r"(?i)\b(?:DEEP_RESEARCH_CONTROL_TOKEN|DEEP_RESEARCH_API_TOKENS|DEEP_RESEARCH_API_TOKEN_TENANTS|"
    r"ADR_DATABASE_URL|OPENAI_API_KEY|OPENROUTER_API_KEY|password|passwd|secret|api_key)\s*[=:]\s*\S+"
)
_TIMEOUT_RE = re.compile(r"(?i)\btimeout\b|timed out")
_COUNT_KEYS = ("passed", "skipped", "failed")
_VERDICT_KEYS = ("verified", "unverified")

#: Command that regenerates the dashboard's test-count file from a JUnit XML report.
TEST_COUNTS_COMMAND = "python scripts/write_test_counts.py --junitxml dashboard_runs/junit.xml --output dashboard_runs/test_counts.json"


def trace_notice(store_enabled: bool, span_count: int) -> str:
    """Copy for the Trace panel when there is nothing to draw (the tab stays enabled)."""
    if span_count:
        return ""
    if not store_enabled:
        return (
            "No trace for this run. The trace store is not enabled for this deployment, so no spans were "
            "recorded. Set TRACE_STORE=postgres (or jsonl) in the scale settings to start recording them."
        )
    return "No trace for this run — no spans were recorded (it ran before tracing was enabled, or in another process)."


def mask_share_url(url: str) -> str:
    """Mask a share token, keeping only the origin and the path shape.

    Share links are read-only URLs whose last path segment (or a token-like query value) is a
    bearer secret. Any rendered share URL must go through this helper so a full token never
    reaches the page.
    """
    parts = urlsplit(url)
    path = parts.path.rstrip("/")
    head, _, segment = path.rpartition("/")
    masked_path = f"{head}/{('•' * 12) if segment else ''}"
    queries: list[str] = []
    for part in parts.query.split("&"):
        if not part:
            continue
        key, _, value = part.partition("=")
        secret = key.lower().endswith(("token", "key", "secret", "sig", "session"))
        queries.append(f"{key}={'•' * 12}" if secret and value else part)
    return urlunsplit((parts.scheme, parts.netloc, masked_path, "&".join(queries), ""))


def display_text(value: Any, *, limit: int = 400) -> str:
    """One line of display text with secret-like values removed."""

    text = " ".join(str("" if value is None else value).split())
    text = _DB_URL_RE.sub("[redacted-url]", text)
    text = _USERINFO_RE.sub(r"\1[redacted]@", text)
    text = _BEARER_RE.sub("Bearer [redacted]", text)
    text = _KEY_RE.sub("[redacted-key]", text)
    text = _QUERY_SECRET_RE.sub(r"\1[redacted]", text)
    text = _INLINE_SECRET_RE.sub(r"\1[redacted]", text)
    text = _ASSIGNMENT_RE.sub("[redacted-setting]", text)
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def _esc(value: Any) -> str:
    return html.escape(display_text(value), quote=True)


def _unavailable(reason: str, **extra: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"available": False, "reason": reason}
    payload.update(extra)
    return payload


def _mode(run: Mapping[str, Any]) -> str:
    params = run.get("params")
    if not isinstance(params, Mapping):
        return ""
    mode = params.get("mode")
    return mode.strip().lower() if isinstance(mode, str) else ""


def _report(run: Mapping[str, Any] | None) -> dict[str, Any]:
    if not isinstance(run, Mapping):
        return {}
    found = report_of(dict(run))
    return found if isinstance(found, dict) else {}


def _as_dict(value: Any) -> dict[str, Any] | None:
    return dict(value) if isinstance(value, Mapping) else None


def _as_list(value: Any) -> list[Any]:
    return list(value) if isinstance(value, list) else []


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _int(value: Any) -> int | None:
    number = _number(value)
    if number is None:
        return None
    return int(number)


def _when(value: Any) -> str:
    if value is None or value == "":
        return NOT_RECORDED
    return display_text(local_time(value) or value)


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _duration(start: Any, end: Any) -> str:
    opened, closed = _parse_dt(start), _parse_dt(end)
    if opened is None or closed is None or closed < opened:
        return NOT_RECORDED
    return fmt_duration((closed - opened).total_seconds())


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def publication_gate_panel(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Gate result and recorded reasons for one run."""

    if not isinstance(run, Mapping):
        return _unavailable("no run selected", result=NOT_AVAILABLE, reasons=[])
    report = _report(run)
    gate = _as_dict(report.get("publication"))
    if gate is None:
        error = _as_dict(report.get("publication_gate_error"))
        if error is not None:
            kind = display_text(error.get("error_type") or "error")
            return _unavailable(f"publication gate failed ({kind})", result=NOT_AVAILABLE, reasons=[])
        status = report.get("publication_status")
        if not isinstance(status, str) or not status.strip():
            return _unavailable("report has no publication gate", result=NOT_AVAILABLE, reasons=[])
        return {
            "available": True,
            "result": _gate_result(status, report.get("verified")),
            "reasons": [NOT_RECORDED],
            "detail": "only publication_status was recorded",
            "source": "report.publication_status",
        }
    reasons = _gate_reasons(gate)
    return {
        "available": True,
        "result": _gate_result(str(gate.get("status") or ""), gate.get("verified")),
        "reasons": reasons or [NOT_RECORDED],
        "detail": _gate_counts(gate.get("counts")),
        "source": "report.publication",
    }


def _gate_result(status: str, verified: Any) -> str:
    cleaned = status.strip().lower()
    if cleaned == "verified" or verified is True and cleaned in {"", "verified"}:
        return "passed"
    if cleaned == "blocked":
        return "blocked"
    if cleaned == "draft":
        return "draft"
    if cleaned:
        return display_text(cleaned)
    if verified is False:
        return "blocked"
    return NOT_AVAILABLE


def _gate_reasons(gate: Mapping[str, Any]) -> list[str]:
    reasons: list[str] = []
    for key in ("errors", "warnings"):
        for item in _as_list(gate.get(key)):
            line = _issue_line(item, warning=key == "warnings")
            if line:
                reasons.append(line)
    return reasons


def _issue_line(item: Any, *, warning: bool) -> str:
    if isinstance(item, str) and item.strip():
        prefix = "warning: " if warning else ""
        return prefix + display_text(item)
    if not isinstance(item, Mapping):
        return ""
    code = display_text(item.get("code") or ("warning" if warning else "issue"))
    message = display_text(item.get("message") or "")
    return f"{code}: {message}" if message else code


def _gate_counts(counts: Any) -> str:
    if not isinstance(counts, Mapping):
        return ""
    parts: list[str] = []
    for key in (
        "claims_total",
        "claims_supported",
        "claims_unsupported",
        "claims_needs_review",
        "citations_invalid",
        "contradictions",
        "errors",
        "warnings",
    ):
        number = _int(counts.get(key))
        if number is not None:
            parts.append(f"{key}={number}")
    return ", ".join(parts)


def claim_panel(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Claims joined to verdicts, evidence snippets and source locators."""

    if not isinstance(run, Mapping):
        return _unavailable("no run selected", items=[], notice="")
    report = _report(run)
    mode = _mode(run)
    items = _assemble_claims(report, mode)
    notice = _verifier_notice(mode, items)
    if not items:
        return _unavailable(
            "report has no claims, verification rows or claim-evidence map",
            items=[],
            notice=notice,
            source="report.verification",
        )
    return {"available": True, "reason": "", "items": items, "notice": notice, "source": "report.verification"}


def _verifier_notice(mode: str, items: list[dict[str, Any]]) -> str:
    if mode == "offline":
        return OFFLINE_NOTICE
    if not items:
        return ""
    kinds = {str(item.get("verifier") or "") for item in items}
    if kinds <= {"offline", "none"}:
        return OFFLINE_NOTICE
    if "offline" in kinds or "none" in kinds:
        return "Some claims are not AI-verified."
    return ""


def _assemble_claims(report: Mapping[str, Any], mode: str) -> list[dict[str, Any]]:
    by_key: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    verification = _as_dict(report.get("verification"))
    for row in _as_list(verification.get("claims") if verification else None):
        _add_verification(by_key, order, row)
    mapping = _as_dict(report.get("claim_evidence_map"))
    for row in _as_list(mapping.get("claims") if mapping else []):
        _add_mapped(by_key, order, row)
    for row in _as_list(report.get("claims")):
        _add_report_claim(by_key, order, row)
    citations = _citations(report)
    evidence = _evidence_text(report)
    items: list[dict[str, Any]] = []
    for key in order:
        items.append(_finish_claim(by_key[key], mode, citations, evidence))
    return items


def _add_key(order: list[str], key: str) -> None:
    if key not in order:
        order.append(key)


def _claim_key(text: str, claim_id: str) -> str:
    if text.strip():
        return "t:" + _norm(text)
    if claim_id:
        return "i:" + claim_id
    return ""


def _bucket(by_key: dict[str, dict[str, Any]], order: list[str], key: str) -> dict[str, Any]:
    _add_key(order, key)
    return by_key.setdefault(key, {"text": "", "claim_id": "", "evidence": [], "citations": []})


def _add_verification(by_key: dict[str, dict[str, Any]], order: list[str], row: Any) -> None:
    if not isinstance(row, Mapping):
        return
    text = str(row.get("claim") or row.get("text") or "")
    key = _claim_key(text, str(row.get("claim_id") or ""))
    if not key:
        return
    bucket = _bucket(by_key, order, key)
    bucket["text"] = text
    bucket["verdict"] = row.get("verdict")
    bucket["verified"] = row.get("verified") if isinstance(row.get("verified"), bool) else None
    bucket["advisory"] = row.get("advisory_only") is True
    bucket["method"] = str(row.get("method") or "")
    bucket["rationale"] = str(row.get("rationale") or "")
    cites = [n for n in _as_list(row.get("citations")) if _int(n) is not None]
    bucket["citations"] = cites


def _add_mapped(by_key: dict[str, dict[str, Any]], order: list[str], row: Any) -> None:
    if not isinstance(row, Mapping):
        return
    text = str(row.get("claim_text") or row.get("text") or "")
    claim_id = str(row.get("claim_id") or "")
    key = _claim_key(text, claim_id)
    if not key:
        return
    bucket = _bucket(by_key, order, key)
    if text and not bucket.get("text"):
        bucket["text"] = text
    if claim_id:
        bucket["claim_id"] = claim_id
    if row.get("overall_status") and "overall" not in bucket:
        bucket["overall"] = row.get("overall_status")
    edges = [edge for edge in _as_list(row.get("evidence")) if isinstance(edge, Mapping)]
    if edges:
        bucket["evidence"] = edges


def _add_report_claim(by_key: dict[str, dict[str, Any]], order: list[str], row: Any) -> None:
    if not isinstance(row, Mapping):
        return
    text = str(row.get("text") or row.get("claim") or "")
    claim_id = str(row.get("id") or row.get("claim_id") or "")
    key = _claim_key(text, claim_id)
    if not key:
        return
    bucket = _bucket(by_key, order, key)
    if text and not bucket.get("text"):
        bucket["text"] = text
    if claim_id and not bucket.get("claim_id"):
        bucket["claim_id"] = claim_id
    if "evidence_ids" not in bucket:
        bucket["evidence_ids"] = [str(item) for item in _as_list(row.get("evidence_ids")) if str(item)]


def _citations(report: Mapping[str, Any]) -> dict[int, dict[str, Any]]:
    found: dict[int, dict[str, Any]] = {}
    for row in _as_list(report.get("citations")):
        if not isinstance(row, Mapping):
            continue
        number = _int(row.get("number"))
        if number is None:
            continue
        found[number] = {"title": row.get("title"), "url": row.get("url")}
    return found


def _evidence_text(report: Mapping[str, Any]) -> dict[str, str]:
    found: dict[str, str] = {}
    for item in _as_list(report.get("evidence_gathered")):
        if not isinstance(item, Mapping):
            continue
        evidence_id = str(item.get("id") or "")
        text = str(item.get("text") or item.get("snippet") or item.get("excerpt") or "")
        if evidence_id and text.strip():
            found[evidence_id] = text
    return found


def _finish_claim(
    bucket: Mapping[str, Any],
    mode: str,
    citations: Mapping[int, Mapping[str, Any]],
    evidence_text: Mapping[str, str],
) -> dict[str, Any]:
    text = display_text(bucket.get("text") or bucket.get("claim_id") or "claim", limit=500)
    verdict = _format_verdict(bucket.get("verified"), bucket.get("verdict"), bucket.get("overall"))
    verifier = _verifier_kind(str(bucket.get("method") or ""), mode)
    snippets, sources = _evidence_rows(bucket, citations, evidence_text)
    return {
        "picker": display_text(text, limit=90),
        "text": text,
        "verdict": verdict,
        "verifier": verifier,
        "method": display_text(bucket.get("method") or "none"),
        "rationale": display_text(bucket.get("rationale") or ""),
        "evidence": snippets,
        "sources": sources,
    }


def _format_verdict(verified: Any, raw: Any, overall: Any) -> str:
    recorded = str(raw or overall or "").strip()
    if verified is True:
        return "VERIFIED"
    if verified is False:
        if recorded and recorded.lower() not in _VERDICT_KEYS:
            return f"UNVERIFIED ({recorded.upper()})"
        return "UNVERIFIED"
    if recorded:
        return recorded.upper()
    return NOT_RECORDED


def _verifier_kind(method: str, mode: str) -> str:
    if mode == "offline":
        return "offline"
    if method.startswith("llm:"):
        return "ai"
    if method.strip():
        return "offline"
    return "none"


def _edge_snippets(
    edges: list[Any],
    evidence_text: Mapping[str, str],
    sources: list[dict[str, str]],
    seen: set[str],
) -> list[dict[str, str]]:
    snippets: list[dict[str, str]] = []
    for edge in edges:
        if not isinstance(edge, Mapping):
            continue
        snippet = str(edge.get("excerpt") or "")
        evidence_id = str(edge.get("evidence_id") or "")
        if not snippet.strip() and evidence_id in evidence_text:
            snippet = evidence_text[evidence_id]
        shown = display_text(snippet) if snippet.strip() else NOT_RECORDED
        snippets.append({"snippet": shown, "verdict": display_text(edge.get("verdict") or NOT_RECORDED)})
        _add_source(sources, seen, edge.get("title"), edge.get("url"), "")
    return snippets


def _id_snippets(evidence_ids: list[Any], evidence_text: Mapping[str, str]) -> list[dict[str, str]]:
    snippets: list[dict[str, str]] = []
    for evidence_id in evidence_ids:
        text = evidence_text.get(str(evidence_id), "")
        if text.strip():
            snippets.append({"snippet": display_text(text), "verdict": NOT_RECORDED})
    return snippets


def _citation_sources(
    numbers: list[Any],
    citations: Mapping[int, Mapping[str, Any]],
    sources: list[dict[str, str]],
    seen: set[str],
) -> None:
    for number in numbers:
        parsed = _int(number)
        cited = citations.get(parsed) if parsed is not None else None
        if cited is None:
            sources.append({"title": NOT_RECORDED, "url": NOT_RECORDED, "citation": str(number)})
            continue
        _add_source(sources, seen, cited.get("title"), cited.get("url"), str(number))


def _evidence_rows(
    bucket: Mapping[str, Any],
    citations: Mapping[int, Mapping[str, Any]],
    evidence_text: Mapping[str, str],
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    sources: list[dict[str, str]] = []
    seen: set[str] = set()
    snippets = _edge_snippets(list(bucket.get("evidence") or []), evidence_text, sources, seen)
    if not snippets:
        snippets = _id_snippets(list(bucket.get("evidence_ids") or []), evidence_text)
    _citation_sources(list(bucket.get("citations") or []), citations, sources, seen)
    if not snippets:
        snippets.append({"snippet": NOT_RECORDED, "verdict": NOT_RECORDED})
    if not sources:
        sources.append({"title": NOT_RECORDED, "url": NOT_RECORDED, "citation": ""})
    return snippets, sources


def _add_source(sources: list[dict[str, str]], seen: set[str], title: Any, url: Any, citation: str) -> None:
    shown_url = display_text(url) if url else NOT_RECORDED
    for existing in sources:
        if existing["url"] != shown_url:
            continue
        if citation and not existing["citation"]:
            existing["citation"] = citation
        return
    identity = shown_url + "|" + citation
    if identity in seen:
        return
    seen.add(identity)
    sources.append(
        {
            "title": display_text(title) if title else NOT_RECORDED,
            "url": shown_url,
            "citation": citation,
        }
    )


def run_timeline(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Step timestamps, durations and status, including timeout and partial when recorded."""

    if not isinstance(run, Mapping):
        return _unavailable("no run selected", steps=[], statuses=[])
    if "steps" not in run or not isinstance(run.get("steps"), list):
        return _unavailable("run has no step list", steps=[], statuses=[])
    report = _report(run)
    failure = _failure_kind(run)
    steps = [_step_row(step, index) for index, step in enumerate(run.get("steps") or []) if isinstance(step, Mapping)]
    _apply_run_timeout(steps, failure)
    statuses = _run_statuses(run, report, failure)
    return {
        "available": True,
        "reason": "",
        "steps": steps,
        "statuses": statuses,
        "partial_reason": display_text(report.get("partial_reason") or ""),
        "source": "run.steps",
    }


def _failure_kind(run: Mapping[str, Any]) -> str:
    result = _as_dict(run.get("result")) or {}
    runtime = _as_dict(result.get("runtime")) or {}
    last = _as_dict(runtime.get("last_failure")) or {}
    kind = str(last.get("failure_kind") or "")
    if kind:
        return kind.strip().lower()
    error = str(run.get("error") or "")
    if _TIMEOUT_RE.search(error):
        return "timeout"
    return ""


def _step_row(step: Mapping[str, Any], index: int) -> dict[str, str]:
    kind = str(step.get("kind") or "")
    stage = STAGES.get(kind)
    fallback = stage[0] if stage else (kind or "step")
    name = display_text(step.get("name") or fallback)
    error = str(step.get("error") or "")
    recorded_kind = str(step.get("failure_kind") or "")
    state = str(step.get("state") or "")
    if _TIMEOUT_RE.search(error) or recorded_kind.strip().lower() == "timeout":
        status = "timeout"
    elif state:
        status = display_text(state)
    else:
        status = NOT_RECORDED
    number = _int(step.get("index"))
    return {
        "index": str(number if number is not None else index),
        "name": name,
        "started": _when(step.get("created_at")),
        "finished": _when(step.get("finished_at")),
        "duration": _duration(step.get("created_at"), step.get("finished_at")),
        "status": status,
        "error": display_text(error) if error else "",
    }


def _apply_run_timeout(steps: list[dict[str, str]], failure: str) -> None:
    if failure != "timeout" or any(step["status"] == "timeout" for step in steps):
        return
    for step in reversed(steps):
        if step["status"] in {"failed", NOT_RECORDED}:
            step["status"] = "timeout"
            return
    if steps:
        steps[-1]["status"] = "timeout"


def _run_statuses(run: Mapping[str, Any], report: Mapping[str, Any], failure: str) -> list[str]:
    statuses: list[str] = []
    status = str(run.get("status") or "").strip()
    if status:
        statuses.append(display_text(status))
    if report.get("partial") is True and "partial" not in statuses:
        statuses.append("partial")
    if failure == "timeout" and "timeout" not in statuses:
        statuses.append("timeout")
    return statuses or [NOT_RECORDED]


def cost_card(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Token and cost figures recorded for one run."""

    if not isinstance(run, Mapping):
        return _cost_missing("no run selected")
    report = _report(run)
    ledger = _ledger_cost(report.get("token_usage"))
    if ledger is not None:
        return ledger
    estimate = _estimate_cost(run)
    if estimate is not None:
        return estimate
    tokens = _runtime_tokens(run)
    if tokens is not None:
        return _cost_payload(tokens=tokens, cost_usd=None, cost_label=NOT_RECORDED, source="result.runtime.usage")
    if _mode(run) == "offline":
        return _cost_payload(
            tokens=None,
            cost_usd=None,
            cost_label="₹0 in offline mode",
            source="offline mode",
        )
    return _cost_missing("no token usage, cost estimate or offline mode recorded")


def _cost_missing(reason: str) -> dict[str, Any]:
    return _unavailable(reason, tokens=None, prompt_tokens=None, completion_tokens=None, cost_usd=None, cost_label=NOT_AVAILABLE, source="")


def _cost_payload(
    *,
    tokens: int | None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    cost_usd: float | None,
    cost_label: str,
    source: str,
) -> dict[str, Any]:
    return {
        "available": True,
        "reason": "",
        "tokens": tokens,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "cost_usd": cost_usd,
        "cost_label": cost_label,
        "source": source,
    }


def _ledger_cost(usage: Any) -> dict[str, Any] | None:
    if not isinstance(usage, Mapping):
        return None
    rows = [row for row in _as_list(usage.get("rows")) if isinstance(row, Mapping)]
    tokens = _int(usage.get("total_tokens"))
    prompt = _sum_rows(rows, "prompt_tokens")
    completion = _sum_rows(rows, "completion_tokens")
    if tokens is None and rows:
        tokens = _sum_rows(rows, "total_tokens")
    cost = _as_dict(usage.get("cost")) or {}
    cost_usd = _number(cost.get("total_usd"))
    if tokens is None and cost_usd is None and not rows:
        return None
    if isinstance(cost_usd, (int, float)):
        status = display_text(cost.get("status") or "recorded")
        label = f"USD {float(cost_usd):.4f} ({status})"
        usd: float | None = float(cost_usd)
    else:
        label = NOT_RECORDED
        usd = None
    return _cost_payload(
        tokens=tokens,
        prompt_tokens=prompt,
        completion_tokens=completion,
        cost_usd=usd,
        cost_label=label,
        source="report.token_usage",
    )


def _sum_rows(rows: list[Mapping[str, Any]], key: str) -> int | None:
    numbers = [_int(row.get(key)) for row in rows]
    if not numbers or any(number is None for number in numbers):
        return None
    return sum(number or 0 for number in numbers)


def _runtime(run: Mapping[str, Any]) -> dict[str, Any]:
    result = _as_dict(run.get("result")) or {}
    return _as_dict(result.get("runtime")) or {}


def _estimate_cost(run: Mapping[str, Any]) -> dict[str, Any] | None:
    runtime = _runtime(run)
    usage = _as_dict(runtime.get("usage")) or {}
    estimate = _as_dict(runtime.get("cost_estimate")) or _as_dict(usage.get("cost_estimate"))
    if estimate is None:
        return None
    total = _number(estimate.get("total"))
    if total is None:
        return None
    currency = display_text(estimate.get("currency") or "USD")
    return _cost_payload(
        tokens=_int(usage.get("tokens")),
        cost_usd=float(total),
        cost_label=f"{currency} {float(total):.4f} (estimated)",
        source="result.runtime.cost_estimate",
    )


def _runtime_tokens(run: Mapping[str, Any]) -> int | None:
    usage = _as_dict(_runtime(run).get("usage")) or {}
    return _int(usage.get("tokens"))


def _blank_cost_total(reason: str, *, missing: int = 0) -> dict[str, Any]:
    return _unavailable(
        reason,
        tokens=None,
        cost_usd=None,
        cost_label=NOT_AVAILABLE,
        runs_recorded=0,
        runs_not_recorded=missing,
        offline_runs=0,
    )


def _fold_cost(card: Mapping[str, Any], acc: dict[str, Any]) -> None:
    if not card.get("available"):
        acc["missing"] += 1
        return
    acc["recorded"] += 1
    if card.get("source") == "offline mode":
        acc["offline"] += 1
    if isinstance(card.get("tokens"), int):
        acc["tokens"] += int(card["tokens"])
        acc["saw_tokens"] = True
    if isinstance(card.get("cost_usd"), float):
        acc["usd"] += float(card["cost_usd"])
        acc["saw_usd"] = True


def _cost_total_label(acc: Mapping[str, Any]) -> str:
    parts: list[str] = []
    if acc["saw_usd"]:
        parts.append(f"USD {float(acc['usd']):.4f}")
    if acc["offline"]:
        parts.append(f"{acc['offline']} offline run(s) at ₹0")
    return " · ".join(parts) if parts else NOT_RECORDED


def cost_total(runs: Sequence[Mapping[str, Any]] | None) -> dict[str, Any]:
    """Sum recorded token and cost figures. Runs with nothing recorded are counted, not invented."""

    if not runs:
        return _blank_cost_total("no runs")
    acc: dict[str, Any] = {
        "recorded": 0,
        "missing": 0,
        "offline": 0,
        "tokens": 0,
        "usd": 0.0,
        "saw_tokens": False,
        "saw_usd": False,
    }
    for run in runs:
        _fold_cost(cost_card(run), acc)
    if acc["recorded"] == 0:
        return _blank_cost_total("no run has recorded token or cost data", missing=int(acc["missing"]))
    return {
        "available": True,
        "reason": "",
        "tokens": int(acc["tokens"]) if acc["saw_tokens"] else None,
        "cost_usd": round(float(acc["usd"]), 4) if acc["saw_usd"] else None,
        "cost_label": _cost_total_label(acc),
        "runs_recorded": int(acc["recorded"]),
        "runs_not_recorded": int(acc["missing"]),
        "offline_runs": int(acc["offline"]),
        "source": "per-run token_usage, cost_estimate or offline mode",
    }


def freshness_panel(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Source freshness labels when the report recorded them."""

    if not isinstance(run, Mapping):
        return _unavailable("no run selected", sources=[])
    report = _report(run)
    data = _as_dict(report.get("freshness"))
    if data is None:
        error = _as_dict(report.get("freshness_error"))
        if error is not None:
            return _unavailable(f"freshness check failed ({display_text(error.get('error_type') or 'error')})", sources=[])
        return _unavailable("report has no freshness object", sources=[])
    summary = _as_dict(data.get("summary")) or {}
    sources = []
    for row in _as_list(data.get("sources"))[:30]:
        if not isinstance(row, Mapping):
            continue
        sources.append(
            {
                "title": display_text(row.get("title") or "source"),
                "label": display_text(row.get("label") or NOT_RECORDED),
                "timestamp": display_text(row.get("timestamp") or NOT_RECORDED),
            }
        )
    return {
        "available": True,
        "reason": "",
        "reference": display_text(data.get("reference_time") or NOT_RECORDED),
        "basis": display_text(data.get("reference_basis") or NOT_RECORDED),
        "summary": {key: _int(summary.get(key)) for key in ("sources_reviewed", "fresh", "stale", "undated", "time_sensitive")},
        "sources": sources,
        "source": "report.freshness",
    }


def contradictions_panel(run: Mapping[str, Any] | None) -> dict[str, Any]:
    """Recorded disagreements. The advisory object wins when both shapes are present."""

    if not isinstance(run, Mapping):
        return _unavailable("no run selected", items=[])
    report = _report(run)
    advisory = _as_dict(report.get("contradiction_advisory"))
    if advisory is not None:
        return _advisory_conflicts(advisory)
    rows = report.get("contradictions")
    if isinstance(rows, list):
        return _list_conflicts(rows)
    error = _as_dict(report.get("contradiction_advisory_error"))
    if error is not None:
        return _unavailable(f"contradiction check failed ({display_text(error.get('error_type') or 'error')})", items=[])
    return _unavailable("report has no contradiction data", items=[])


def _advisory_conflicts(advisory: Mapping[str, Any]) -> dict[str, Any]:
    summary = _as_dict(advisory.get("summary")) or {}
    items = [_conflict_item(row) for row in _as_list(advisory.get("items"))[:20] if isinstance(row, Mapping)]
    count = _int(summary.get("conflict_count"))
    return {
        "available": True,
        "reason": "",
        "count": count if count is not None else len(items),
        "items": items,
        "source": "report.contradiction_advisory",
    }


def _list_conflicts(rows: list[Any]) -> dict[str, Any]:
    items = [_conflict_item(row) for row in rows[:20] if isinstance(row, Mapping)]
    return {
        "available": True,
        "reason": "",
        "count": len(items),
        "items": items,
        "source": "report.contradictions",
    }


def _conflict_item(row: Mapping[str, Any]) -> dict[str, Any]:
    sides: list[str] = []
    for side in _as_list(row.get("sides")):
        if isinstance(side, Mapping):
            text = display_text(side.get("claim_text") or "")
            if text:
                sides.append(text)
    if not sides:
        for claim in _as_list(row.get("claims")):
            text = display_text(claim)
            if text:
                sides.append(text)
    return {
        "kind": display_text(row.get("kind") or NOT_RECORDED),
        "reason": display_text(row.get("reason") or NOT_RECORDED),
        "sides": sides or [NOT_RECORDED],
    }


def system_health_view(
    *,
    tenant_mode: bool | None,
    restricted_role_guard: bool | None,
    legacy_control_token: str | None,
) -> dict[str, Any]:
    """On/off flags. ``legacy_control_token`` is only ``allowed`` or ``refused`` when a setting says so."""

    rows = [
        _flag(
            "Tenant mode",
            tenant_mode,
            detail="On when DEEP_RESEARCH_API_TOKEN_TENANTS has a tenant binding. Bindings and tokens are not shown.",
        ),
        _flag(
            "DB restricted-role guard",
            restricted_role_guard,
            detail="ADR_DB_REQUIRE_RESTRICTED_ROLE. The database URL is not shown.",
        ),
        _legacy_row(legacy_control_token),
    ]
    return {"rows": rows, "source": "settings"}


def _flag(name: str, value: bool | None, *, detail: str) -> dict[str, str]:
    if value is None:
        return {"name": name, "value": NOT_AVAILABLE, "detail": "setting could not be read"}
    return {"name": name, "value": "on" if value else "off", "detail": detail}


def _legacy_row(policy: str | None) -> dict[str, str]:
    if policy in {"allowed", "refused"}:
        return {"name": "Legacy control token", "value": policy, "detail": "Read from settings. The token value is not shown."}
    if policy == "off":
        return {
            "name": "Legacy control token",
            "value": "off",
            "detail": "No control token is configured, so the legacy token is disabled.",
        }
    return {
        "name": "Legacy control token",
        "value": NOT_AVAILABLE,
        "detail": (
            "No setting records whether the legacy control token is allowed or refused. "
            "The control API accepts a configured DEEP_RESEARCH_CONTROL_TOKEN and exposes no refuse switch. "
            "The token value is not shown."
        ),
    }


def read_system_health() -> dict[str, Any]:
    """Read tenant mode, the restricted-role guard and the legacy-token policy.

    The legacy token is reported as ``allowed``/``refused``/``off`` only; its value is
    never read into the result, logged or rendered.
    """
    tenant: bool | None
    try:
        from deep_research.security.api_tokens import TokenRegistry

        tenant = bool(TokenRegistry.from_env().tenants)
    except Exception:
        tenant = None
    restricted: bool | None
    try:
        from deep_research.scale.config import ScaleSettings

        restricted = bool(ScaleSettings().db_require_restricted_role)
    except Exception:
        restricted = None
    legacy: str | None
    try:
        from deep_research.security.api_tokens import TokenRegistry, legacy_token_permitted

        registry = TokenRegistry.from_env()
        if not registry.configured:
            legacy = "off"
        else:
            legacy = "allowed" if legacy_token_permitted(registry) else "refused"
    except Exception:
        legacy = None
    return system_health_view(tenant_mode=tenant, restricted_role_guard=restricted, legacy_control_token=legacy)


def default_test_counts_path(root: Path) -> Path:
    override = os.environ.get("DEEP_RESEARCH_TEST_COUNTS_FILE", "").strip()
    if override:
        return Path(override)
    return root / "test_counts.json"


def load_test_counts(path: Path) -> dict[str, Any]:
    """Read passed/skipped/failed from a generated JSON file. Missing or invalid files are not available."""

    if not path.is_file():
        return _counts_missing("no generated test-count file")
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return _counts_missing("test-count file could not be read")
    if not isinstance(payload, dict):
        return _counts_missing("test-count file is not a JSON object")
    counts: dict[str, int] = {}
    for key in _COUNT_KEYS:
        value = payload.get(key)
        if type(value) is not int or value < 0:
            return _counts_missing("test-count file is missing passed, skipped or failed integers")
        counts[key] = value
    generated = payload.get("generated_at")
    return {
        "available": True,
        "reason": "",
        "passed": counts["passed"],
        "skipped": counts["skipped"],
        "failed": counts["failed"],
        "generated_at": display_text(generated) if isinstance(generated, str) else "",
        "source": "generated test-count file",
    }


def _counts_missing(reason: str) -> dict[str, Any]:
    return _unavailable(reason, passed=None, skipped=None, failed=None, generated_at="", source="generated test-count file")


def trust_bundle(
    run: Mapping[str, Any] | None,
    runs: Sequence[Mapping[str, Any]] | None,
    *,
    health: Mapping[str, Any],
    test_counts: Mapping[str, Any],
) -> dict[str, Any]:
    """All trust panels for one run plus system-wide health, totals and test counts."""

    return {
        "publication": publication_gate_panel(run),
        "claims": claim_panel(run),
        "timeline": run_timeline(run),
        "cost": cost_card(run),
        "cost_total": cost_total(list(runs or [])),
        "freshness": freshness_panel(run),
        "contradictions": contradictions_panel(run),
        "health": dict(health),
        "test_counts": dict(test_counts),
    }


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _panel(title: str, body: str) -> str:
    return f"<div class='panel'><div class='ph'>{html.escape(title)}</div>{body}</div>"


def _kv(rows: list[tuple[str, str]]) -> str:
    return "".join(f"<div class='kv'><span>{html.escape(key)}</span><span>{html.escape(value)}</span></div>" for key, value in rows)


def _badge(value: str) -> str:
    css = {
        "passed": "b-ok",
        "on": "b-ok",
        "allowed": "b-ok",
        "VERIFIED": "b-ok",
        "succeeded": "b-ok",
        "ai": "b-ok",
        "AI judge": "b-ok",
        "blocked": "b-bad",
        "timeout": "b-bad",
        "failed": "b-bad",
        "refused": "b-bad",
        "off": "b-off",
        "partial": "b-wait",
        "draft": "b-wait",
        "offline": "b-off",
        "none": "b-off",
        "not available": "b-off",
        "UNVERIFIED": "b-off",
    }.get(value, "b-wait")
    return f"<span class='badge {css}'>{html.escape(value)}</span>"


def _na(title: str, reason: str) -> str:
    return _panel(title, f"<div class='muted'>{html.escape(NOT_AVAILABLE)} — {html.escape(reason)}</div>")


def render_system_html(health: Mapping[str, Any], test_counts: Mapping[str, Any]) -> str:
    """System health and generated test counts."""

    return _health_html(health) + _counts_html(test_counts)


def render_trust_html(bundle: Mapping[str, Any], *, claim_index: int = 0) -> str:
    """HTML for every trust panel. Values are already redacted; this only escapes markup."""

    parts = [
        _publication_html(bundle.get("publication")),
        _claims_html(bundle.get("claims"), claim_index),
        _timeline_html(bundle.get("timeline")),
        _cost_html(bundle.get("cost"), bundle.get("cost_total")),
        _freshness_html(bundle.get("freshness")),
        _contradictions_html(bundle.get("contradictions")),
        render_system_html(_mapping(bundle.get("health")), _mapping(bundle.get("test_counts"))),
    ]
    return "".join(parts)


def _publication_html(panel: Any) -> str:
    if not isinstance(panel, Mapping) or not panel.get("available"):
        reason = panel.get("reason") if isinstance(panel, Mapping) else "no publication gate"
        return _na("Publication gate", str(reason or "no publication gate"))
    reasons = _list(panel.get("reasons"))
    fallback = f"<div class='muted'>{html.escape(NOT_RECORDED)}</div>"
    reason_html = "".join(f"<div class='st-row'>{_esc(line)}</div>" for line in reasons) or fallback
    detail = str(panel.get("detail") or "")
    detail_html = f"<div class='muted'>{_esc(detail)}</div>" if detail else ""
    body = f"<div class='kv'><span>Result</span><span>{_badge(str(panel.get('result') or NOT_AVAILABLE))}</span></div>"
    body += detail_html + reason_html
    source = panel.get("source")
    if source:
        body += f"<div class='muted'>Source: {_esc(source)}</div>"
    return _panel("Publication gate", body)


def _claims_html(panel: Any, claim_index: int) -> str:
    if not isinstance(panel, Mapping) or not panel.get("available"):
        reason = panel.get("reason") if isinstance(panel, Mapping) else "no claims"
        notice = str(panel.get("notice") or "") if isinstance(panel, Mapping) else ""
        banner = f"<div class='note'><b>{html.escape(notice)}</b></div>" if notice else ""
        return banner + _na("Claim, evidence and source", str(reason or "no claims"))
    items = [item for item in _list(panel.get("items")) if isinstance(item, Mapping)]
    notice = str(panel.get("notice") or "")
    banner = f"<div class='note'><b>{html.escape(notice)}</b></div>" if notice else ""
    if not items:
        return banner + _na("Claim, evidence and source", "no claims")
    index = claim_index if 0 <= claim_index < len(items) else 0
    item = items[index]
    verifier = str(item.get("verifier") or "none")
    label = {"ai": "AI judge", "offline": "offline", "none": "none"}.get(verifier, verifier)
    evidence = _list(item.get("evidence"))
    sources = _list(item.get("sources"))
    evidence_html = "".join(_snippet_line(row) for row in evidence)
    source_html = "".join(_source_line(row) for row in sources if isinstance(row, Mapping))
    verdict = _badge(str(item.get("verdict") or NOT_RECORDED))
    method = _esc(item.get("method") or "none")
    body = (
        f"<div class='kv'><span>Verdict</span><span>{verdict}</span></div>"
        f"<div class='kv'><span>Verifier</span><span>{_badge(label)} "
        f"<span class='muted'>{method}</span></span></div>"
        f"<div style='margin:8px 0'>{_esc(item.get('text'))}</div>"
        f"<div class='ph'>Evidence</div>{evidence_html}<div class='ph'>Sources</div>{source_html}"
    )
    if item.get("rationale"):
        body += f"<div class='muted'>{_esc(item.get('rationale'))}</div>"
    return banner + _panel("Claim, evidence and source", body)


def _snippet_line(row: Any) -> str:
    text = row.get("snippet") if isinstance(row, Mapping) else row
    return f"<div class='st-row'><div style='min-width:0;flex:1'>{_esc(text)}</div></div>"


def _source_line(row: Mapping[str, Any]) -> str:
    citation = str(row.get("citation") or "")
    prefix = f"[{citation}] " if citation else ""
    return (
        f"<div class='st-row'><div style='min-width:0;flex:1'>{_esc(prefix + str(row.get('title') or NOT_RECORDED))}"
        f"<div class='muted'>{_esc(row.get('url') or NOT_RECORDED)}</div></div></div>"
    )


def _timeline_html(panel: Any) -> str:
    if not isinstance(panel, Mapping) or not panel.get("available"):
        reason = panel.get("reason") if isinstance(panel, Mapping) else "no steps"
        return _na("Run timeline", str(reason or "no steps"))
    statuses = _list(panel.get("statuses"))
    chips = " ".join(_badge(str(status)) for status in statuses)
    rows = []
    for step in _list(panel.get("steps")):
        if not isinstance(step, Mapping):
            continue
        error = f" · {_esc(step.get('error'))}" if step.get("error") else ""
        rows.append(
            "<div class='st-row'><div style='min-width:0;flex:1'>"
            f"{_esc(step.get('index'))}. {_esc(step.get('name'))}"
            f"<div class='muted'>{_esc(step.get('started'))} → {_esc(step.get('finished'))} · {_esc(step.get('duration'))}"
            f"{error}</div></div>"
            f"{_badge(str(step.get('status') or NOT_RECORDED))}</div>"
        )
    extra = f"<div class='muted'>{_esc(panel.get('partial_reason'))}</div>" if panel.get("partial_reason") else ""
    empty = "<div class='muted'>No steps recorded.</div>" if not rows else ""
    return _panel("Run timeline", f"<div style='margin-bottom:8px'>{chips}</div>{extra}{''.join(rows)}{empty}")


def _cost_html(card: Any, total: Any) -> str:
    return _panel("Cost and tokens", _one_cost("This run", card) + _one_cost("All runs", total))


def _one_cost(title: str, card: Any) -> str:
    if not isinstance(card, Mapping) or not card.get("available"):
        reason = card.get("reason") if isinstance(card, Mapping) else "not recorded"
        missing = html.escape(str(reason))
        return f"<div class='ph'>{html.escape(title)}</div><div class='muted'>{html.escape(NOT_AVAILABLE)} — {missing}</div>"
    tokens = card.get("tokens")
    token_text = str(tokens) if isinstance(tokens, int) else NOT_RECORDED
    rows = [("Tokens", token_text), ("Cost", str(card.get("cost_label") or NOT_RECORDED))]
    if isinstance(card.get("runs_recorded"), int):
        rows.append(("Runs with figures", str(card.get("runs_recorded"))))
        rows.append(("Runs not recorded", str(card.get("runs_not_recorded"))))
    source = card.get("source")
    body = f"<div class='ph'>{html.escape(title)}</div>" + _kv(rows)
    if source:
        body += f"<div class='muted'>Source: {_esc(source)}</div>"
    return body


def _freshness_html(panel: Any) -> str:
    if not isinstance(panel, Mapping) or not panel.get("available"):
        reason = panel.get("reason") if isinstance(panel, Mapping) else "no freshness data"
        return _na("Freshness", str(reason or "no freshness data"))
    summary = _mapping(panel.get("summary"))
    rows = [
        (key.replace("_", " "), NOT_RECORDED if summary.get(key) is None else str(summary.get(key)))
        for key in ("sources_reviewed", "fresh", "stale", "undated", "time_sensitive")
    ]
    body = _kv([("Reference", str(panel.get("reference") or NOT_RECORDED)), ("Basis", str(panel.get("basis") or NOT_RECORDED))] + rows)
    for source in panel.get("sources") or []:
        if isinstance(source, Mapping):
            label = _badge(str(source.get("label") or NOT_RECORDED))
            body += f"<div class='st-row'>{label}<div style='min-width:0;flex:1'>{_esc(source.get('title'))}</div></div>"
    body += "<div class='muted'>Source: report.freshness</div>"
    return _panel("Freshness", body)


def _contradictions_html(panel: Any) -> str:
    if not isinstance(panel, Mapping) or not panel.get("available"):
        reason = panel.get("reason") if isinstance(panel, Mapping) else "no contradiction data"
        return _na("Contradictions", str(reason or "no contradiction data"))
    count = panel.get("count")
    body = f"<div class='kv'><span>Conflicts</span><span>{html.escape(str(count if count is not None else NOT_RECORDED))}</span></div>"
    for item in panel.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        sides = " · ".join(str(side) for side in item.get("sides") or [])
        body += (
            "<div class='st-row'><div style='min-width:0;flex:1'>"
            f"<b>{_esc(item.get('kind'))}</b> — {_esc(item.get('reason'))}"
            f"<div class='muted'>{_esc(sides)}</div></div></div>"
        )
    source = panel.get("source") or "report"
    body += f"<div class='muted'>Source: {_esc(source)}</div>"
    return _panel("Contradictions", body)


def _health_html(health: Mapping[str, Any]) -> str:
    rows = health.get("rows") if isinstance(health.get("rows"), list) else []
    if not rows:
        return _na("System health", "settings could not be read")
    body = ""
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        body += (
            f"<div class='kv'><span>{_esc(row.get('name'))}</span><span>{_badge(str(row.get('value') or NOT_AVAILABLE))}</span></div>"
            f"<div class='muted'>{_esc(row.get('detail'))}</div>"
        )
    return _panel("System health", body)


def _counts_html(counts: Mapping[str, Any]) -> str:
    if not counts.get("available"):
        reason = str(counts.get("reason") or "no generated test-count file")
        body = (
            "<div class='note'><b>Run pytest to populate</b></div>"
            "<div class='muted'>Counts come from a generated JUnit summary and are never hardcoded. "
            f"Right now there is no usable count file ({html.escape(reason)}).</div>"
            "<div class='ph' style='margin-top:8px'>Command</div>"
            f"<div class='muted' style='word-break:break-all'>{html.escape(TEST_COUNTS_COMMAND)}</div>"
        )
        return _panel("Test counts", body)
    rows = [(key, str(counts.get(key))) for key in _COUNT_KEYS]
    generated = str(counts.get("generated_at") or "")
    body = _kv(rows)
    if generated:
        body += f"<div class='muted'>Generated {html.escape(generated)}</div>"
    body += "<div class='muted'>Source: generated test-count file. Counts are not hardcoded.</div>"
    return _panel("Test counts", body)
