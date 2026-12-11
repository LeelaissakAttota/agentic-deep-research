"""Contradiction detection across the claims of a report.

Two kinds of disagreement are reported, both found offline:

* **cross-source** — two cited claims about the same subject (high term
  overlap) that cite different sources and disagree: opposite negation, an
  antonym pair (increase/decrease, safe/unsafe, ...) or conflicting figures
  for the same unit;
* **claim vs source** — a claim the verifier marked ``contradicted``.
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from deep_research.evidence.claim import normalize_claim_text
from deep_research.verification.fact_check import ExtractedClaim
from deep_research.verification.text import content_terms, jaccard, negated, stem

SCHEMA_VERSION = "1.0"
TASK_ID = "P5-03"

ANTONYMS: tuple[tuple[str, str], ...] = (
    ("increase", "decrease"),
    ("rise", "fall"),
    ("higher", "lower"),
    ("more", "less"),
    ("safe", "unsafe"),
    ("cheap", "expensive"),
    ("benefit", "harm"),
    ("effective", "ineffective"),
    ("growth", "decline"),
    ("gain", "loss"),
    ("improve", "worsen"),
    ("positive", "negative"),
    ("support", "oppose"),
    ("strong", "weak"),
    ("success", "failure"),
    ("faster", "slower"),
    ("larger", "smaller"),
)
_FIGURE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(%|percent|mw|gw|kw|kwh|twh|billion|million|thousand|years?|people|usd|\$)", re.IGNORECASE)
_MIN_OVERLAP = 0.3


def _figures(text: str) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for value, unit in _FIGURE.findall(text):
        unit = unit.lower().rstrip("s") if unit.lower() not in ("%", "percent") else "%"
        out.setdefault(unit, set()).add(value.replace(",", ""))
    return out


def _words(text: str) -> set[str]:
    return {stem(w) for w in re.findall(r"[a-z]+", text.lower())}


def _antonym(a: set[str], b: set[str]) -> tuple[str, str] | None:
    for x, y in ANTONYMS:
        sx, sy = stem(x), stem(y)
        if (sx in a and sy in b and sy not in a and sx not in b) or (sy in a and sx in b and sx not in a and sy not in b):
            return (x, y)
    return None


def find_contradictions(
    claims: Sequence[ExtractedClaim], verification: Mapping[str, Any] | None = None, *, max_items: int = 20
) -> list[dict[str, Any]]:
    """Pairs of disagreeing claims plus claims contradicted by their own sources."""
    found: list[dict[str, Any]] = []
    terms = [content_terms(c.text) for c in claims]
    words = [_words(c.text) for c in claims]
    for i in range(len(claims)):
        for j in range(i + 1, len(claims)):
            a, b = claims[i], claims[j]
            if set(a.citations) == set(b.citations):
                continue  # same source(s): not a cross-source disagreement
            overlap = jaccard(terms[i], terms[j])
            if overlap < _MIN_OVERLAP:
                continue
            reason = _disagreement(a.text, b.text, words[i], words[j])
            if reason:
                found.append(
                    {
                        "kind": "cross_source",
                        "claims": [a.text, b.text],
                        "citations": [a.citations, b.citations],
                        "reason": reason,
                        "overlap": round(overlap, 2),
                    }
                )
    for row in (verification or {}).get("claims") or []:
        if isinstance(row, dict) and row.get("verdict") == "contradicted":
            found.append(
                {
                    "kind": "claim_vs_source",
                    "claims": [row.get("claim")],
                    "citations": [row.get("citations")],
                    "reason": str(row.get("rationale") or "the cited source disagrees"),
                }
            )
    return found[:max_items]


def _disagreement(a: str, b: str, wa: set[str], wb: set[str]) -> str | None:
    if negated(a) != negated(b):
        return "one claim negates the other"
    pair = _antonym(wa, wb)
    if pair:
        return f"opposite direction ({pair[0]} vs {pair[1]})"
    fa, fb = _figures(a), _figures(b)
    for unit in fa.keys() & fb.keys():
        if fa[unit].isdisjoint(fb[unit]):
            return f"conflicting figures ({', '.join(sorted(fa[unit]))} vs {', '.join(sorted(fb[unit]))} {unit})"
    return None


def contradictions_markdown(items: Sequence[Mapping[str, Any]], *, claim_count: int) -> str:
    title = "## Contradictions and disagreements"
    if not items:
        return f"{title}\n\nNo contradictions detected among {claim_count} cited claims."
    lines = []
    for item in items:
        cites = " vs ".join("[" + ", ".join(str(n) for n in c or []) + "]" for c in item.get("citations") or [])
        quoted = " ⟷ ".join(f"“{c}”" for c in item.get("claims") or [])
        label = "Sources disagree" if item.get("kind") == "cross_source" else "Claim not backed by its source"
        lines.append(f"- **{label}** {cites}: {quoted} — {item.get('reason')}")
    return f"{title}\n\n{len(items)} potential conflict(s) found; check the cited sources before relying on them.\n\n" + "\n".join(lines)


# --- P5-03: additive, advisory contradiction section -------------------------
# This builder is a pure reader of the report artifacts. It never merges,
# rewrites or drops a claim: every disagreement keeps both sides with the
# evidence identifiers already present on the report.


def _rows(value: Any) -> list[Mapping[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, Mapping)]


def _clean(value: Any, limit: int = 400) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _detection_inputs(
    records: Sequence[Mapping[str, Any]],
) -> tuple[list[ExtractedClaim], dict[str, list[int]], dict[int, list[str]], list[str]]:
    """Map real evidence ids to integer codes accepted by ``find_contradictions``."""
    all_ids = sorted({str(eid) for row in records for eid in (row.get("evidence_ids") or []) if str(eid)})
    code_of = {eid: index + 1 for index, eid in enumerate(all_ids)}
    evidence_of = {code: [eid] for eid, code in code_of.items()}
    extracted: list[ExtractedClaim] = []
    by_text: dict[str, list[int]] = {}
    for row in records:
        text = _clean(row.get("text"))
        if not text:
            continue
        eids = [str(eid) for eid in (row.get("evidence_ids") or []) if str(eid) in code_of]
        codes = [code_of[eid] for eid in eids]
        extracted.append(ExtractedClaim(text=text, citations=codes, section=_clean(row.get("section")) or "Findings"))
        by_text.setdefault(normalize_claim_text(text), codes)
    return extracted, by_text, evidence_of, all_ids


def _verification_input(source: Mapping[str, Any], by_text: Mapping[str, list[int]]) -> dict[str, Any]:
    """Only explicit 'contradicted' verdicts become claim-vs-source items."""
    verification_source = source.get("verification")
    checks = _rows(verification_source.get("claims")) if isinstance(verification_source, Mapping) else []
    rows: list[dict[str, Any]] = []
    for row in checks:
        if str(row.get("verdict")) != "contradicted":
            continue
        text = _clean(row.get("claim"))
        rows.append(
            {
                "claim": text,
                "citations": by_text.get(normalize_claim_text(text), []),
                "verdict": "contradicted",
                "rationale": _clean(row.get("rationale")) or "the cited source disagrees",
            }
        )
    return {"claims": rows}


def _side(
    text: Any,
    codes: Any,
    records: Sequence[Mapping[str, Any]],
    evidence_of: Mapping[int, list[str]],
) -> dict[str, Any]:
    """One preserved side: exact report claim text plus its real evidence ids."""
    ids: list[str] = []
    claim_ids: list[str] = []
    for code in codes if isinstance(codes, list) else []:
        for eid in evidence_of.get(code, []):
            if eid not in ids:
                ids.append(eid)
    for row in records:
        if _clean(row.get("text")) == _clean(text):
            claim_id = str(row.get("id") or "") or None
            if claim_id and claim_id not in claim_ids:
                claim_ids.append(claim_id)
    return {
        "claim_id": claim_ids[0] if claim_ids else None,
        "claim_text": _clean(text),
        "evidence_ids": ids,
    }


def _conflict_items(
    found: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
    evidence_of: Mapping[int, list[str]],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for conflict in found:
        kind = str(conflict.get("kind") or "")
        codes = conflict.get("citations") or []
        texts = conflict.get("claims") or []
        sides = [_side(text, codes[index] if index < len(codes) else [], records, evidence_of) for index, text in enumerate(texts)]
        item: dict[str, Any] = {
            "kind": kind,
            "reason": _clean(conflict.get("reason")),
            "sides": sides,
            "overlap": conflict.get("overlap"),
        }
        if kind == "claim_vs_source":
            item["verification_rationale"] = _clean(conflict.get("reason"))
        items.append(item)
    return items


def build_contradictions(report: Mapping[str, Any], *, max_items: int = 20) -> dict[str, Any]:
    """Build the advisory ``contradiction_advisory`` object from a report.

    Deterministic and offline. ``find_contradictions`` does the detection; this
    wrapper enriches each result with the report's real claim and evidence ids.
    Two conflicting claims are always returned as two separate sides.
    """
    source: Mapping[str, Any] = report if isinstance(report, Mapping) else {}
    records = _rows(source.get("claims"))
    extracted, by_text, evidence_of, all_ids = _detection_inputs(records)
    verification = _verification_input(source, by_text)
    found = find_contradictions(extracted, verification, max_items=max_items)
    items = _conflict_items(found, records, evidence_of)

    cross = [item for item in items if item["kind"] == "cross_source"]
    both_sides = all(len(item["sides"]) == 2 and all(side["claim_text"] for side in item["sides"]) for item in cross)
    ids_preserved = all(set(side["evidence_ids"]).issubset(set(all_ids)) for item in items for side in item["sides"])
    return {
        "schema_version": SCHEMA_VERSION,
        "task": TASK_ID,
        "advisory": True,
        "blocking": False,
        "items": items,
        "summary": {
            "claims_reviewed": len(extracted),
            "conflict_count": len(items),
            "cross_source_count": len(cross),
            "claim_vs_source_count": len(items) - len(cross),
            "both_sides_preserved": both_sides,
            "evidence_ids_preserved": ids_preserved,
        },
    }


def contradictions_report_markdown(bundle: Mapping[str, Any]) -> str:
    """Render the advisory bundle: both sides and their evidence ids stay visible."""
    data: Mapping[str, Any] = bundle if isinstance(bundle, Mapping) else {}
    items = _rows(data.get("items"))
    title = "## Contradictions and disagreements (Advisory)"
    if not items:
        summary = data.get("summary")
        reviewed = int(summary.get("claims_reviewed") or 0) if isinstance(summary, Mapping) else 0
        return f"{title}\n\nNo contradictions detected among {reviewed} cited claims."
    lines = [
        title,
        "",
        f"{len(items)} potential conflict(s) found. Both sides are preserved as recorded; no claim is merged or rewritten.",
        "",
    ]
    for item in items:
        label = "Sources disagree" if item.get("kind") == "cross_source" else "Claim not backed by its source"
        lines.append(f"- **{label}** — {_clean(item.get('reason'))}")
        for side in _rows(item.get("sides")):
            ids = ", ".join(str(value) for value in (side.get("evidence_ids") or [])) or "none recorded"
            lines.append(f"  - {_clean(side.get('claim_text'))} — evidence: {ids}")
    return "\n".join(lines)
