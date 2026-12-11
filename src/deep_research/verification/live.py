"""Opt-in live citation verification (P4-03).

Advisory only: results are stored under ``live_verification`` and never rewrite
the report's existing verification, contradictions, evidence or citations. All
fetches go through the existing SSRF-guarded WebFetchTool (which also validates
every redirect hop since P3-06). With no fetcher, this module performs no network
I/O and reports status ``disabled``.
"""

from __future__ import annotations

from typing import Any

from deep_research.verification.fact_check import extract_claims, heuristic_verdict


async def _fetch_text(fetcher: Any, url: str) -> tuple[str | None, str]:
    from deep_research.tools.tool import ToolRequest

    try:
        result = await fetcher.execute(ToolRequest(tool_name="web_fetch", parameters={"url": url}))
    except Exception as exc:
        # Advisory-only path: a broken fetcher must never abort report generation.
        return None, type(exc).__name__
    if not getattr(result, "success", False):
        return None, str(getattr(result, "error", "fetch_failed")) or "fetch_failed"
    output = getattr(result, "output", None)
    if isinstance(output, str):
        return output, ""
    text = getattr(output, "text", None)
    return (text if isinstance(text, str) else None), "" if text else "no_text"


async def live_verify(
    report: dict[str, Any], excerpts: dict[int, str], *, fetcher: Any | None = None, max_sources: int = 5
) -> dict[str, Any]:
    """Re-fetch a bounded set of cited URLs and record advisory verdicts."""
    base: dict[str, Any] = {
        "schema_version": 1,
        "task": "P4-03",
        "status": "disabled",
        "checked": 0,
        "results": [],
        "blocking": False,
        "reason": "live citation verification is not enabled",
    }
    if fetcher is None or max_sources <= 0:
        return base

    citations = report.get("citations")
    if not isinstance(citations, list):
        citations = []
    claims = extract_claims(str(report.get("content") or ""))
    results: list[dict[str, Any]] = []
    for citation in citations[:max_sources]:
        if not isinstance(citation, dict):
            continue
        number = citation.get("number")
        url = citation.get("url")
        if not isinstance(url, str) or not url.startswith(("http://", "https://")):
            results.append({"number": number, "url": None, "status": "unavailable", "reason": "no public URL", "method": "live-heuristic"})
            continue
        text, error = await _fetch_text(fetcher, url)
        if text is None:
            results.append(
                {"number": number, "url": url, "status": "unavailable", "reason": error or "fetch_failed", "method": "live-heuristic"}
            )
            continue
        claim_texts = [claim.text for claim in claims if number in getattr(claim, "citations", [])] or [
            str(report.get("content") or "")[:500]
        ]
        excerpt = excerpts.get(number, "") if isinstance(number, int) else ""
        verdict, confidence, rationale = heuristic_verdict(claim_texts[0], [text, excerpt])
        results.append(
            {
                "number": number,
                "url": url,
                "status": "checked",
                "verdict": verdict,
                "confidence": confidence,
                "rationale": rationale,
                "method": "live-heuristic",
            }
        )

    checked = sum(1 for item in results if item["status"] == "checked")
    return {
        "schema_version": 1,
        "task": "P4-03",
        "status": "checked" if checked else "inconclusive",
        "checked": checked,
        "results": results,
        "blocking": False,
        "reason": "" if checked else "no cited source could be re-fetched",
    }
