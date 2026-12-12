"""Export a finished research report to Markdown, JSON, PDF, DOCX or PPTX.

All renderers take the report dict produced by the report agent (``title``,
``content`` markdown with ``[n]`` citation markers, ``citations``) and return
bytes. PDF/DOCX/PPTX use the optional ``export`` extra (fpdf2, python-docx,
python-pptx); a missing library raises :class:`ExportUnavailable` with the pip
command instead of failing obscurely.
"""

from __future__ import annotations

import base64
import binascii
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

FORMATS: dict[str, tuple[str, str]] = {
    "pdf": ("application/pdf", "pdf"),
    "docx": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
    "pptx": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"),
    "json": ("application/json", "json"),
    "md": ("text/markdown", "md"),
    "html": ("text/html", "html"),
}
_INSTALL = 'pip install "Agentic Deep Research[export]"'


class ExportUnavailable(RuntimeError):
    """The library for this format is not installed."""


@dataclass
class Block:
    kind: str  # "h1" | "h2" | "h3" | "p" | "li" | "table" | "badge" | "chart" | "image" | "note" | "banner"
    text: str
    rows: list[list[str]] = field(default_factory=list)
    color: tuple[int, int, int] | None = None
    chart: dict[str, Any] | None = None
    image: tuple[str, bytes] | None = None


@dataclass
class Doc:
    title: str
    blocks: list[Block] = field(default_factory=list)
    sources: list[dict[str, Any]] = field(default_factory=list)
    claims: list[dict[str, Any]] = field(default_factory=list)
    meta: list[str] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    images: list[tuple[str, bytes]] = field(default_factory=list)
    media_notes: list[str] = field(default_factory=list)
    sectioned: bool = False


def _count_chart(
    chart_id: str, title: str, source: object, labels: dict[str, str], keys: tuple[str, ...], kind: str, unit: str, explanation: str
) -> dict[str, Any] | None:
    data: list[dict[str, Any]] = []
    if isinstance(source, dict):
        for key in keys:
            value = source.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                data.append({"label": labels.get(key, key), "value": float(value)})
    if not data:
        return None
    return {"id": chart_id, "title": title, "kind": kind, "unit": unit, "data": data, "explanation": explanation}


def advisory_charts(report: dict[str, Any]) -> list[dict[str, Any]]:  # noqa: C901 - flat chart builders
    """Extra pie/donut/bar views built from the finished advisory data."""
    out: list[dict[str, Any]] = []
    verification = report.get("verification")
    if isinstance(verification, dict):
        chart = _count_chart(
            "verdict_pie",
            "Verdict mix (pie)",
            verification.get("counts"),
            {
                "supported": "Supported",
                "partially_supported": "Partial",
                "unsupported": "Unsupported",
                "contradicted": "Contradicted",
                "no_evidence": "No evidence",
                "unverified": "Unverified",
            },
            ("supported", "partially_supported", "unsupported", "contradicted", "no_evidence", "unverified"),
            "pie",
            "claims",
            "How the heuristic/LLM verdicts are distributed across cited claims. Advisory signal only — not a fact check.",
        )
        if chart:
            out.append(chart)
    credibility = report.get("source_credibility")
    if isinstance(credibility, dict):
        chart = _count_chart(
            "credibility_donut",
            "Source credibility (donut)",
            credibility.get("summary"),
            {"well_supported": "Well supported", "limited": "Limited", "insufficient_metadata": "Insufficient metadata"},
            ("well_supported", "limited", "insufficient_metadata"),
            "donut",
            "sources",
            "Sources grouped by traceable metadata (authors, venue, year). A domain tier alone is never treated as proof.",
        )
        if chart:
            out.append(chart)
    freshness = report.get("freshness")
    if isinstance(freshness, dict):
        chart = _count_chart(
            "freshness_pie",
            "Source freshness (pie)",
            freshness.get("summary"),
            {"fresh": "Fresh", "stale": "Stale", "undated": "Undated", "time_sensitive": "Time-sensitive"},
            ("fresh", "stale", "undated", "time_sensitive"),
            "pie",
            "sources",
            "Freshness relative to the report's reference time; undated or stale sources need human checking.",
        )
        if chart:
            out.append(chart)
    grounding = report.get("grounding")
    if isinstance(grounding, dict):
        chart = _count_chart(
            "grounding_bar",
            "Grounding status (bar)",
            grounding.get("summary"),
            {
                "supported": "Supported",
                "weakly_supported": "Weak",
                "contradicted": "Contradicted",
                "unverified": "Unverified",
                "insufficient_evidence": "Insufficient",
            },
            ("supported", "weakly_supported", "contradicted", "unverified", "insufficient_evidence"),
            "bar",
            "claims",
            "Claim-by-claim advisory grounding: whether linked evidence actually supports each claim.",
        )
        if chart:
            out.append(chart)
    scores = report.get("claim_scores")
    if isinstance(scores, list):
        bands: dict[str, float] = {}
        for row in scores:
            if isinstance(row, dict) and row.get("label"):
                label = str(row["label"])
                bands[label] = bands.get(label, 0) + 1
        chart = _count_chart(
            "confidence_bar",
            "Claim confidence bands (bar)",
            bands,
            {"High": "High", "Medium": "Medium", "Low": "Low", "Unverified": "Unverified"},
            ("High", "Medium", "Low", "Unverified"),
            "bar",
            "claims",
            "Heuristic, uncalibrated confidence bands from source count and credibility — not measured probabilities.",
        )
        if chart:
            out.append(chart)
    for saved in report.get("charts") or []:
        if isinstance(saved, dict) and saved.get("id") == "section_citations" and saved.get("data"):
            out.append(
                {
                    "id": "citations_line",
                    "title": "Citations trend (line graph)",
                    "kind": "line",
                    "unit": "citations",
                    "data": saved["data"],
                    "explanation": "Citation counts across report sections as a connected line — shows where evidence is concentrated.",
                }
            )
            break
    if isinstance(grounding, dict):
        chart = _count_chart(
            "grounding_pie",
            "Grounding mix (pie)",
            grounding.get("summary"),
            {
                "supported": "Supported",
                "contradicted": "Contradicted",
                "unverified": "Unverified",
                "insufficient_evidence": "Insufficient evidence",
            },
            ("supported", "contradicted", "unverified", "insufficient_evidence"),
            "pie",
            "claims",
            "Claim-to-evidence grounding statuses as shares of all checked claims — multiple colours for each status.",
        )
        if chart:
            out.append(chart)
    return out


def _plain(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), text)
    text = re.sub(r"(?<!\w)[*_](\S[^*_]*?)[*_](?!\w)", r"\1", text)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1 (\2)", text)
    return " ".join(text.split())


def parse(report: dict[str, Any]) -> Doc:  # noqa: C901 - one linear markdown scan
    """Markdown report -> neutral block list; the trailing '## Sources' section becomes ``sources``."""

    doc = Doc(title=_plain(str(report.get("title") or "Research report")))
    content = str(report.get("content") or "")
    content = re.split(r"\n#{1,3}\s*Sources\s*\n", "\n" + content, maxsplit=1)[0]
    para: list[str] = []
    table: list[list[str]] = []

    def flush() -> None:
        if para:
            doc.blocks.append(Block("p", _plain(" ".join(para))))
            para.clear()
        if table:
            width = max(len(r) for r in table)
            doc.blocks.append(Block("table", "", [r + [""] * (width - len(r)) for r in table]))
            table.clear()

    for raw in content.splitlines():
        line = raw.strip()
        heading = re.match(r"^(#{1,3})\s+(.*)$", line)
        bullet = re.match(r"^(?:[-*\u2022]|\d+[.)])\s+(.*)$", line)
        if line.startswith("|") and line.count("|") >= 2:
            if para:
                doc.blocks.append(Block("p", _plain(" ".join(para))))
                para.clear()
            cells = [_plain(c) for c in line.strip("|").split("|")]
            if not all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells if c):
                table.append(cells)
            continue
        if table:
            flush()
        if not line:
            flush()
        elif heading:
            flush()
            doc.blocks.append(Block(f"h{len(heading.group(1))}", _plain(heading.group(2))))
        elif bullet:
            flush()
            doc.blocks.append(Block("li", _plain(bullet.group(1))))
        else:
            para.append(line)
    flush()
    cites = report.get("citations") or report.get("sources") or []
    doc.sources = [c for c in cites if isinstance(c, dict)]
    if "claim_scores" not in report and doc.sources:
        from deep_research.evidence.scoring import claim_scores, score_citations

        score_citations(doc.sources)
        report = {**report, "claim_scores": claim_scores(str(report.get("content") or ""), doc.sources)}
    doc.claims = [c for c in report.get("claim_scores") or [] if isinstance(c, dict)]
    doc.charts = [c for c in report.get("charts") or [] if isinstance(c, dict)]
    doc.charts.extend(advisory_charts(report))
    for item in report.get("attachments") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").lower()
        name = str(item.get("name") or "attachment")
        data = str(item.get("data") or "")
        if (kind.startswith("image") or data.startswith("data:image/")) and "," in data:
            try:
                doc.images.append((name, base64.b64decode(data.split(",", 1)[1])))
            except (ValueError, binascii.Error):
                continue
        elif kind.startswith(("video", "audio", "media")):
            url = str(item.get("url") or item.get("source_url") or "")
            doc.media_notes.append(f"{kind}: {name}" + (f" — {url}" if url else " (link not provided)"))
    stamp = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    models = ", ".join(str(m) for m in report.get("models_used") or [])
    doc.meta = [f"Generated {stamp} by Agentic Deep Research"]
    if models:
        doc.meta.append(f"Models (free tier): {models}")
    return doc


def source_line(src: dict[str, Any]) -> str:
    title = _plain(str(src.get("title") or src.get("url") or "Untitled source"))
    url = str(src.get("url") or "")
    cred = src.get("credibility") if isinstance(src.get("credibility"), dict) else None
    tail = f" (credibility: {cred.get('label')} {cred.get('score')})" if cred else ""
    return f"[{src.get('number', '?')}] {title}" + (f" - {url}" if url else "") + tail


def claim_line(claim: dict[str, Any]) -> str:
    from deep_research.evidence.scoring import clean_claim_text

    label = f" {claim['label']}" if claim.get("label") else ""
    cites = "".join(f"[{n}]" for n in claim.get("citations") or [])
    text = clean_claim_text(str(claim.get("text", ""))) if cites else str(claim.get("text", ""))
    return f"{int(round(float(claim.get('confidence', 0)) * 100))}%{label} - {_plain(text)}{' ' + cites if cites else ''}"


_CHARTS_PALETTES = (
    ((194, 89, 58), (30, 64, 175), (46, 139, 87), (149, 90, 154), (214, 160, 40), (60, 140, 160)),
    ((32, 112, 180), (220, 120, 40), (96, 160, 90), (186, 78, 120), (120, 96, 190), (200, 170, 50)),
    ((46, 139, 120), (200, 90, 70), (70, 110, 190), (170, 120, 60), (140, 70, 150), (90, 160, 180)),
    ((212, 100, 60), (60, 130, 170), (110, 160, 70), (190, 90, 140), (90, 90, 180), (200, 175, 70)),
)


_BACKGROUND_TINTS = (
    (250, 247, 242),
    (243, 248, 252),
    (248, 243, 250),
    (242, 250, 246),
)


def _title_font(size: int, bold: bool = True) -> Any:
    """Small black bold title font; falls back to Pillow's default on any platform."""
    try:
        from PIL import ImageFont

        name = "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"
        return ImageFont.truetype(name, size)
    except Exception:
        from PIL import ImageFont

        return ImageFont.load_default()


def _palette_for(chart: dict[str, Any]) -> tuple[tuple[int, int, int], ...]:
    """Pick and rotate a palette from the chart id so each graph looks different."""
    seed = sum(ord(char) for char in str(chart.get("id") or chart.get("title") or "chart"))
    base = _CHARTS_PALETTES[seed % len(_CHARTS_PALETTES)]
    shift = seed % len(base)
    return base[shift:] + base[:shift]


def chart_png(chart: dict[str, Any]) -> io.BytesIO | None:  # noqa: C901 - flat PNG renderer
    """Render a chart spec as a coloured PNG (bar, pie or donut)."""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    rows: list[tuple[str, float]] = []
    for item in chart.get("data") or []:
        if not isinstance(item, dict):
            continue
        try:
            value = float(item.get("value") or 0)
        except (TypeError, ValueError):
            continue
        rows.append((str(item.get("label") or ""), value))
    if not rows:
        return None
    rows = rows[:12]
    title = str(chart.get("title") or "Chart")
    kind = str(chart.get("kind") or "bar").lower()
    palette = _palette_for(chart)

    if kind in ("pie", "donut"):
        total = sum(value for _, value in rows) or 1.0
        height = max(420, 70 + len(rows) * 36)
        image = Image.new("RGB", (900, height), "white")
        draw = ImageDraw.Draw(image)
        draw.text((12, 6), title[:70], fill=(20, 24, 33), font=_title_font(15))
        radius = min(170, (height - 70) // 2)
        cx, cy = 210, 45 + radius
        angle = -90.0
        if len(rows) == 1:
            # One category (100%) -> colour the disc in six even wedges so the
            # diagram is still readable as a colourful pie; the legend keeps
            # the honest single value and percentage.
            for wedge in range(6):
                start = -90.0 + wedge * 60.0
                draw.pieslice(
                    [cx - radius, cy - radius, cx + radius, cy + radius],
                    start=start,
                    end=start + 60.0,
                    fill=palette[wedge % len(palette)],
                    outline=(255, 255, 255),
                    width=2,
                )
        else:
            for index, (_label, value) in enumerate(rows):
                end = angle + 360.0 * value / total
                draw.pieslice(
                    [cx - radius, cy - radius, cx + radius, cy + radius],
                    start=angle,
                    end=end,
                    fill=palette[index % len(palette)],
                    outline=(255, 255, 255),
                    width=2,
                )
                angle = end
        if kind == "donut":
            inner = radius // 2
            draw.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], fill="white")
        for index, (label, value) in enumerate(rows):
            y = 45 + index * 36
            draw.rectangle([440, y, 462, y + 20], fill=palette[index % len(palette)])
            draw.text((472, y + 3), f"{label[:28]}  {value:g} ({value / total * 100:.0f}%)", fill=(30, 36, 45))
    elif kind == "line":
        height = 320
        seed = sum(ord(char) for char in str(chart.get("id") or chart.get("title") or "line"))
        background = _BACKGROUND_TINTS[seed % len(_BACKGROUND_TINTS)]
        image = Image.new("RGB", (900, height), background)
        draw = ImageDraw.Draw(image)
        draw.text((12, 6), title[:70], fill=(20, 24, 33), font=_title_font(15))
        left, right, top, bottom = 80, 25, 45, height - 45
        peak = max(value for _, value in rows) or 1.0
        plot_w = 900 - left - right
        # Horizontal and vertical grid lines with value/category labels.
        for level in range(5):
            gy = bottom - (bottom - top) * level / 4
            draw.line([(left, gy), (900 - right, gy)], fill=(210, 210, 210), width=1)
            draw.text((8, gy - 6), f"{peak * level / 4:.0f}", fill=(90, 90, 90))
        for index, (label, _value) in enumerate(rows):
            gx = float(left) + plot_w * index / max(1, len(rows) - 1)
            draw.line([(gx, top), (gx, bottom)], fill=(222, 222, 222), width=1)
            draw.text((gx - 20, bottom + 8), label[:12], fill=(70, 70, 70))
        points = []
        for index, (_label, value) in enumerate(rows):
            px = float(left) + plot_w * index / max(1, len(rows) - 1)
            py = float(bottom) - (bottom - top) * value / peak
            points.append((px, py))
        draw.line(points, fill=palette[0], width=3)
        for index, (px, py) in enumerate(points):
            color = palette[index % len(palette)]
            draw.ellipse([px - 6, py - 6, px + 6, py + 6], fill=color, outline="white", width=2)
            draw.text((px - 20, bottom + 8), rows[index][0][:12], fill=(70, 70, 70))
    else:
        left, right, bar_h, gap = 250, 100, 22, 8
        height = 48 + len(rows) * (bar_h + gap)
        image = Image.new("RGB", (900, height), "white")
        draw = ImageDraw.Draw(image)
        draw.text((12, 6), title[:70], fill=(20, 24, 33), font=_title_font(15))
        peak = max(value for _, value in rows) or 1.0
        for index, (label, value) in enumerate(rows):
            y = 36 + index * (bar_h + gap)
            bar = max(2, int((900 - left - right) * value / peak))
            draw.rectangle([left, y, left + bar, y + bar_h], fill=palette[index % len(palette)])
            draw.text((8, y + 6), label[:34], fill=(30, 36, 45))
            draw.text((left + bar + 6, y + 6), f"{value:g}", fill=(30, 36, 45))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    buf.seek(0)
    return buf


def export_report(report: dict[str, Any], fmt: str) -> bytes:
    fmt = fmt.lower().lstrip(".")
    if fmt not in FORMATS:
        raise ValueError(f"unsupported export format {fmt!r}; use one of {', '.join(FORMATS)}")
    doc = build_document(report)
    if fmt == "json":
        return json.dumps(document_to_dict(doc), indent=2, ensure_ascii=False, default=str).encode("utf-8")
    if fmt == "md":
        return render_markdown(doc).encode("utf-8")
    if fmt == "html":
        return render_document_html(doc).encode("utf-8")
    renderer = {"pdf": _pdf, "docx": _docx, "pptx": _pptx}[fmt]
    return renderer(doc)


def block_text(block: Block) -> str:
    return block.text if block.kind != "table" else "\n".join(" | ".join(r) for r in block.rows)


def to_markdown(report: dict[str, Any]) -> str:
    return render_markdown(build_document(report))


def export_filename(report: dict[str, Any], fmt: str, run_id: str | None = None) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", str(report.get("title") or "report")).strip("-").lower()[:60] or "report"
    stem = stem.removeprefix("research-report-") or stem
    return f"{stem}{'-' + run_id[:8] if run_id else ''}.{FORMATS[fmt][1]}"


# ------------------------------------------------------- report structure v2
_SECTION_1 = "Section 1 — Title & Summary"
_SECTION_2 = "Section 2 — Charts & Key Metrics"
_SECTION_3 = "Section 3 — Proof of Evidence"
_SYNTHETIC_BANNER = "Synthetic demo content — not real research."
_GREEN = (20, 110, 60)
_RED = (170, 35, 45)
_AMBER = (150, 90, 0)
_MUTED = (90, 95, 105)
_ADVISORY_HEADINGS = (
    "claim verification",
    "contradictions",
    "charts",
    "sources",
    "claim-to-evidence map",
    "source credibility",
    "source freshness",
    "source deduplication",
    "coverage",
    "grounding",
    "critic",
    "quality evaluation",
    "evidence publication gate",
    "publication gate",
)
_NUM_UNIT = re.compile(
    r"(\d+(?:[.,]\d+)?(?:\s*[-–]\s*\d+(?:[.,]\d+)?)?)\s*"
    r"(%|percent|per[ -]cent|years?|months?|weeks?|days?|hours?|minutes?|seconds?|"
    r"GB|MB|TB|MW|GW|kW|dollars?|USD|euros?|€|°C|degrees?\s*C)",
    re.I,
)


def _clean(value: str) -> str:
    """Collapse whitespace without changing the text."""
    return " ".join(str(value).split())


def _clean_title(report: dict[str, Any]) -> str:
    """Title = the user's question (drop the 'Research Report:' label)."""
    title = _plain(str(report.get("title") or ""))
    title = re.sub(r"^Research Report\s*:\s*", "", title, flags=re.I)
    return title or "Research report"


def _as_dict(value: Any) -> dict[str, Any]:
    """Return a mapping-shaped value as a dict, or an empty dict.

    Keeping the isinstance check inside a helper lets mypy narrow the result;
    an inline ternary re-reads the value and loses the narrowing.
    """
    return value if isinstance(value, dict) else {}


def _gate(report: dict[str, Any]) -> dict[str, Any]:
    gate = report.get("publication")
    if not isinstance(gate, dict) or not gate:
        gate = report.get("gate")
    return _as_dict(gate)


def _gate_rows(gate: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = gate.get(key)
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _gate_reason(gate: dict[str, Any]) -> str:
    parts: list[str] = []
    seen: set[str] = set()
    reason = _clean(str(gate.get("reason") or ""))
    if reason:
        parts.append(reason)
        seen.add(reason)
    for key in ("errors", "warnings"):
        items = gate.get(key)
        if isinstance(items, list):
            for item in items[:3]:
                if isinstance(item, dict):
                    code = _clean(str(item.get("code") or ""))
                    message = _clean(str(item.get("message") or ""))
                    part = f"{code}: {message}" if code else message
                elif item:
                    part = _clean(str(item))
                else:
                    continue
                if part and part not in seen:
                    seen.add(part)
                    parts.append(part)
    if isinstance(gate.get("warnings"), list) and len(gate["warnings"]) > 3:
        parts.append(f"{len(gate['warnings'])} gate warning(s)")
    return "; ".join(part for part in parts if part) or "gate did not verify this report"


def _badge(report: dict[str, Any]) -> tuple[str, tuple[int, int, int], str]:
    gate = _gate(report)
    if not gate:
        return "BLOCKED – NOT VERIFIED", _RED, "no publication gate result (fail-closed)"
    if gate.get("skipped"):
        skipped_reason = _clean(str(gate.get("reason") or "synthetic demo without claim records"))
        return "BLOCKED – NOT VERIFIED", _RED, f"publication gate skipped: {skipped_reason}"
    if gate.get("verified") is True:
        return "VERIFIED", _GREEN, _clean(str(gate.get("reason") or "gate verified"))
    return "BLOCKED – NOT VERIFIED", _RED, _gate_reason(gate)


def _mode(report: dict[str, Any]) -> str:
    synthetic = report.get("synthetic") is True or str(report.get("research_mode") or "").lower() == "offline"
    return "OFFLINE-SYNTHETIC" if synthetic else "LIVE"


def _date(report: dict[str, Any]) -> str:
    for key in ("generated_at", "created_at", "timestamp"):
        value = report.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:10]
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _run_id(report: dict[str, Any], gate: dict[str, Any]) -> str:
    for key in ("run_id", "request_id"):
        value = report.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:8]
    for key in ("citations", "claims"):
        for row in _gate_rows(gate, key):
            if isinstance(row, dict) and row.get("research_run"):
                return str(row["research_run"])[:8]
    return "unknown"


def _claims(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows = report.get("claim_scores")
    if not isinstance(rows, list):
        verification = report.get("verification")
        rows = verification.get("claims") if isinstance(verification, dict) else None
    if not isinstance(rows, list) or not rows:
        # Some saved fixtures omit claim_scores; re-derive them from the
        # synthesis body so exports stay faithful to what was published.
        content = str(report.get("content") or "")
        citations = _citations(report)
        if content and citations:
            try:
                from deep_research.evidence.scoring import claim_scores

                rows = claim_scores(content, citations)
            except Exception:
                rows = []
    return [row for row in rows or [] if isinstance(row, dict)] if isinstance(rows, list) else []


def _citations(report: dict[str, Any]) -> list[dict[str, Any]]:
    rows = report.get("citations") or report.get("sources") or []
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _claim_text(claim: dict[str, Any]) -> str:
    return _plain(str(claim.get("text") or claim.get("claim") or ""))


def _claim_confidence(claim: dict[str, Any]) -> float:
    try:
        return max(0.0, min(1.0, float(claim.get("confidence", 0) or 0)))
    except (TypeError, ValueError):
        return 0.0


def _claim_citations(claim: dict[str, Any]) -> list[str]:
    values = claim.get("citations") or []
    if isinstance(values, dict):
        values = values.get("numbers") or []
    return [str(value) for value in values if isinstance(value, (int, str)) and str(value).isdigit()]


def _body_content(report: dict[str, Any]) -> str:
    """The synthesis body, without the advisory sections the report agent appends."""
    content = str(report.get("content") or "")
    body = content.strip()
    heading = re.compile(r"^\s{0,3}#{1,3}\s+(.+?)\s*#*\s*$", re.M)
    split_at = len(body)
    for match in heading.finditer(body):
        label = match.group(1).strip().casefold()
        if any(label == advisory or label.startswith(advisory) for advisory in _ADVISORY_HEADINGS):
            split_at = match.start()
            break
    body = body[:split_at].strip()
    body = re.sub(r"^\s*\**DEMO[^\n]*\**\s*\n", "", body, count=1, flags=re.I).strip()
    return body


def _blocks_from_content(content: str) -> list[Block]:
    """Reuse the markdown block parser for the report body."""
    if not content.strip():
        return []
    return parse({"title": "Report body", "content": content}).blocks


def _narrative_text(body: str) -> str:
    """Plain prose from the report body, without headings, tables or list markers."""
    lines: list[str] = []
    for raw in body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if re.match(r"^#{1,6}\s+", line):
            continue
        if line.startswith("|"):
            continue
        line = re.sub(r"^(?:[-*+]\s+|>\s*)", "", line)
        lines.append(line)
    return " ".join(lines)


def _exec_bullets(claims: list[dict[str, Any]], body: str) -> list[str]:
    ordered = sorted(claims, key=lambda item: (_claim_confidence(item), len(_claim_text(item))), reverse=True)
    bullets = [f"{_claim_text(claim)} (confidence {int(round(_claim_confidence(claim) * 100))}%)" for claim in ordered[:5]]
    if len(bullets) < 3:
        sentences = re.split(r"(?<=[.!?])\s+", _narrative_text(body))
        for sentence in sentences:
            if len(bullets) >= 3:
                break
            sentence = sentence.strip()
            if len(sentence) >= 40:
                bullets.append(sentence[:400])
    while len(bullets) < 3:
        bullets.append("No additional claim-level evidence was extracted for this run.")
    return bullets[:5]


def _bottom_line(claims: list[dict[str, Any]], badge_text: str) -> str:
    if claims:
        top = max(claims, key=lambda item: _claim_confidence(item))
        return f"{_claim_text(top)} Evidence gate: {badge_text}."
    return f"No claims were extracted. Evidence gate: {badge_text}."


def _numeric_claim_rows(claims: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    seen: set[tuple[str, str, str]] = set()
    for claim in claims:
        text = _claim_text(claim)
        for match in _NUM_UNIT.finditer(text):
            value = match.group(1).replace(",", "")
            unit = match.group(2).lower()
            if unit.startswith("%"):
                unit = "percent"
            start = max(0, match.start() - 60)
            end = min(len(text), match.end() + 60)
            label = _plain(" ".join(text[start:end].split()))
            key = (label[:120], value, unit)
            if key in seen:
                continue
            seen.add(key)
            rows.append([label[:180], value, unit, ", ".join(_claim_citations(claim)) or "—"])
    return rows


def _metric_rows(
    report: dict[str, Any],
    claims: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    gate: dict[str, Any],
) -> list[list[str]]:
    verification = _as_dict(report.get("verification"))
    counts = _as_dict(verification.get("counts"))
    gate_counts = _as_dict(gate.get("counts"))
    rows = [
        ["Claims in run", str(len(claims)), "claims", "all"],
        ["Citations in run", str(len(citations)), "sources", "all"],
        ["Claims supported (H5)", str(counts.get("supported", 0)), "claims", "all"],
        ["Claims unsupported (H5)", str(counts.get("unsupported", 0)), "claims", "all"],
        [
            "Citations valid (gate)",
            f"{gate_counts.get('citations_valid', 0)} of {gate_counts.get('citations_total', len(citations))}",
            "citations",
            "gate",
        ],
    ]
    rows.extend(_numeric_claim_rows(claims))
    if not _numeric_claim_rows(claims):
        rows.append(["Numeric values with units in claims", "none", "—", "—"])
    return rows


def _verification_counts(report: dict[str, Any]) -> list[dict[str, Any]]:
    verification = _as_dict(report.get("verification"))
    counts = _as_dict(verification.get("counts"))
    gate = _gate(report)
    gate_counts = _as_dict(gate.get("counts"))
    labels = {
        "supported": "Supported",
        "partially_supported": "Partially supported",
        "unsupported": "Unsupported",
        "contradicted": "Contradicted",
        "no_evidence": "No evidence",
        "unverified": "Unverified",
    }
    out: list[dict[str, Any]] = []
    for key, label in labels.items():
        value = counts.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            out.append({"label": label, "value": float(value)})
    if not out:
        for key, label in (
            ("claims_supported", "Supported"),
            ("claims_partially_supported", "Partially supported"),
            ("claims_unsupported", "Unsupported"),
            ("claims_conflicting", "Contradicted"),
            ("claims_needs_review", "Needs review"),
        ):
            value = gate_counts.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                out.append({"label": label, "value": float(value)})
    return out


def _chart_verdicts(report: dict[str, Any]) -> dict[str, Any] | None:
    data = _verification_counts(report)
    if not data:
        return None
    return {
        "id": "claim_verdicts",
        "title": "Claims by verification verdict",
        "kind": "bar",
        "unit": "claims",
        "data": data,
        "explanation": "Counts from the run's H5 verification verdicts; advisory and uncalibrated.",
    }


def _chart_sources(citations: list[dict[str, Any]]) -> dict[str, Any] | None:
    counts: dict[str, float] = {}
    for citation in citations:
        url = str(citation.get("url") or "")
        domain = urlparse(url).netloc.lower() if url else "no URL"
        if domain.startswith("www."):
            domain = domain[4:]
        counts[domain] = counts.get(domain, 0) + 1
    if not counts:
        return None
    data = [{"label": label, "value": float(value)} for label, value in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]
    return {
        "id": "source_domains",
        "title": "Sources by domain",
        "kind": "bar",
        "unit": "sources",
        "data": data,
        "explanation": "Count of run citations grouped by domain; derived from the citation list only.",
    }


def _series_from_claims(claims: list[dict[str, Any]]) -> dict[str, Any] | None:
    points: dict[int, float] = {}
    for claim in claims:
        text = _claim_text(claim)
        match = re.search(
            r"from\s+([\d,]+(?:\.\d+)?)\s*(?:in\s*)?(\d{4})\s+to\s+([\d,]+(?:\.\d+)?)\s*(?:in\s*)?(\d{4})",
            text,
            re.I,
        )
        if match:
            points[int(match.group(2))] = float(match.group(1).replace(",", ""))
            points[int(match.group(4))] = float(match.group(3).replace(",", ""))
            continue
        for found in re.finditer(r"\b(?:in|by|during)\s+(\d{4})\b[^.]{0,40}?([\d,]+(?:\.\d+)?)", text, re.I):
            year = int(found.group(1))
            if 1990 <= year <= 2100:
                points[year] = float(found.group(2).replace(",", ""))
    if len(points) < 2:
        return None
    data = [{"label": str(year), "value": value} for year, value in sorted(points.items())]
    return {
        "id": "numeric_series",
        "title": "Numeric series from claims",
        "kind": "line",
        "unit": "value",
        "data": data,
        "explanation": "Points extracted from years and numbers that appear in the run's claims; no values were added.",
    }


def _chart_specs(
    report: dict[str, Any],
    claims: list[dict[str, Any]],
    citations: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    specs: list[dict[str, Any]] = []
    seen: set[str] = set()
    verdict = _chart_verdicts(report)
    for saved in report.get("charts") or []:
        if not (isinstance(saved, dict) and saved.get("data")):
            continue
        if saved.get("id") == "verification" and verdict:
            # The overall verdict chart below covers the same run data; keep
            # one chart instead of a per-section duplicate.
            continue
        specs.append(saved)
        seen.add(str(saved.get("id") or saved.get("title") or ""))
    if verdict and str(verdict["id"]) not in seen:
        specs.append(verdict)
        seen.add(str(verdict["id"]))
    sources = _chart_sources(citations)
    if sources and str(sources["id"]) not in seen:
        specs.append(sources)
        seen.add(str(sources["id"]))
    series = _series_from_claims(claims)
    if series and str(series["id"]) not in seen:
        specs.append(series)
    return specs


def _findings_rows(claims: list[dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for claim in claims:
        rows.append(
            [
                str(claim.get("section") or "Findings"),
                _claim_text(claim)[:400],
                f"{int(round(_claim_confidence(claim) * 100))}%",
                ", ".join(_claim_citations(claim)) or "—",
            ]
        )
    return rows


def _gate_citation_map(gate: dict[str, Any]) -> dict[str, dict[str, Any]]:
    mapped: dict[str, dict[str, Any]] = {}
    for row in _gate_rows(gate, "citations"):
        number = row.get("number")
        key = str(number) if number is not None else str(row.get("source_id") or "")
        if key:
            mapped[key] = row
    return mapped


def _claims_by_source(
    report: dict[str, Any],
    gate: dict[str, Any],
    citations: list[dict[str, Any]],
) -> dict[str, list[str]]:
    mapped: dict[str, list[str]] = {}
    for row in _gate_rows(gate, "claims"):
        source_ids = {
            str(item.get("source_id")) for item in (row.get("evidence") or []) if isinstance(item, dict) and item.get("source_id")
        }
        text = _plain(str(row.get("claim_text") or row.get("claim") or ""))
        for source_id in source_ids:
            mapped.setdefault(source_id, []).append(text)
    for claim in _claims(report):
        text = _claim_text(claim)
        for number in _claim_citations(claim):
            citation = next((item for item in citations if str(item.get("number")) == str(number)), None)
            if citation and citation.get("source_id"):
                mapped.setdefault(str(citation["source_id"]), []).append(text)
    return mapped


def _citation_row(citation: dict[str, Any], gate_row: dict[str, Any], claim_text: str) -> list[str]:
    number = citation.get("number")
    if len(claim_text) > 400:
        claim_text = claim_text[:397] + "..."
    publisher = str(citation.get("publisher") or citation.get("venue") or "")
    authors = citation.get("authors")
    if not publisher and isinstance(authors, str) and authors:
        publisher = authors.split(",")[0] + (" et al." if "," in authors else "")
    year = str(citation.get("year") or citation.get("date") or "")
    publisher_date = f"{publisher} ({year})" if publisher and year else (publisher or year or "—")
    excerpt = str(citation.get("excerpt") or gate_row.get("excerpt") or "")
    if len(excerpt) > 400:
        excerpt = excerpt[:397] + "..."
    return [
        str(number if number is not None else "—"),
        claim_text or "— (not cited by any claim)",
        str(citation.get("title") or gate_row.get("document") or "—"),
        str(citation.get("url") or gate_row.get("url") or "—"),
        publisher_date,
        excerpt or "—",
        str(gate_row.get("status") or "unverified"),
    ]


def _citation_rows(report: dict[str, Any], gate: dict[str, Any]) -> list[list[str]]:
    citations = _citations(report)
    gate_citations = _gate_citation_map(gate)
    claims_by_source = _claims_by_source(report, gate, citations)
    rows: list[list[str]] = []
    for citation in citations:
        number = citation.get("number")
        key = str(number) if number is not None else str(citation.get("source_id") or "")
        gate_row = gate_citations.get(key) or {}
        source_id = str(citation.get("source_id") or gate_row.get("source_id") or "")
        claim_text = " ".join(dict.fromkeys(claims_by_source.get(source_id, [])))
        rows.append(_citation_row(citation, gate_row, claim_text))
    known = {str(citation.get("number")) for citation in citations}
    for key, row in gate_citations.items():
        if not key.isdigit() or key in known:
            continue
        rows.append(
            [
                key,
                "— (not cited in report)",
                str(row.get("document") or "—"),
                str(row.get("url") or "—"),
                "—",
                "—",
                str(row.get("status") or "unverified"),
            ]
        )
    return rows


def _claim_status_rows(gate: dict[str, Any], statuses: set[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for claim in _gate_rows(gate, "claims"):
        if str(claim.get("status") or "").upper() not in statuses:
            continue
        reasons = [
            f"{item.get('code')}: {item.get('message')}" if isinstance(item, dict) else str(item)
            for item in (claim.get("errors") or []) + (claim.get("warnings") or [])
        ]
        rows.append([_plain(str(claim.get("claim_text") or ""))[:400], str(claim.get("status") or "—"), "; ".join(reasons) or "—"])
    return rows


def _gate_summary_rows(gate: dict[str, Any]) -> list[list[str]]:
    counts = _as_dict(gate.get("counts"))
    citations_total = int(counts.get("citations_total") or 0)
    citations_valid = int(counts.get("citations_valid") or 0)
    claims_total = int(counts.get("claims_total") or 0)
    claims_supported = int(counts.get("claims_supported") or 0)
    decision = "VERIFIED" if gate.get("verified") is True else "BLOCKED"
    if gate.get("skipped"):
        decision = "BLOCKED (gate skipped)"
    return [
        ["Citations valid", f"{citations_valid} of {citations_total}", "citations"],
        ["Claims supported", f"{claims_supported} of {claims_total}", "claims"],
        ["Claims partially supported", str(counts.get("claims_partially_supported", 0)), "claims"],
        ["Claims unsupported", str(counts.get("claims_unsupported", 0)), "claims"],
        ["Claims conflicting", str(counts.get("claims_conflicting", 0)), "claims"],
        ["Claims needs review", str(counts.get("claims_needs_review", 0)), "claims"],
        ["Gate decision", decision, ""],
        ["Gate reason", _gate_reason(gate), ""],
    ]


def _methodology_rows(report: dict[str, Any], gate: dict[str, Any]) -> list[list[str]]:
    stages = [
        ("Planning", bool(report.get("plan")) or bool(report.get("plans"))),
        ("Retrieval", bool(report.get("citations")) or bool(report.get("evidence_gathered"))),
        ("Analysis/synthesis", bool(report.get("content"))),
        ("H5 claim verification", isinstance(report.get("verification"), dict)),
        ("Citation-to-evidence verification", isinstance(report.get("citation_verification"), dict)),
        ("Source credibility", isinstance(report.get("source_credibility"), dict)),
        ("Freshness", isinstance(report.get("freshness"), dict)),
        ("Source deduplication", isinstance(report.get("source_dedup"), dict)),
        ("Coverage", isinstance(report.get("coverage"), dict)),
        ("Grounding", isinstance(report.get("grounding"), dict)),
        ("Critic", isinstance(report.get("critic"), dict)),
        ("Quality evaluation", isinstance(report.get("quality_evaluation"), dict)),
        (
            "Contradiction detection",
            isinstance(report.get("contradictions"), dict) or isinstance(report.get("contradiction_advisory"), dict),
        ),
        ("Publication gate (FV-11)", bool(gate)),
    ]
    timestamp = report.get("generated_at") or report.get("created_at") or "not recorded by the report"
    models = report.get("models_used") or []
    if isinstance(models, list) and models:
        model_text = ", ".join(str(item) for item in models)
    else:
        model_text = "none recorded (snippet/rule-based synthesis)"
    metadata = _as_dict(report.get("metadata"))
    providers = metadata.get("search_providers")
    provider_text = ", ".join(str(item) for item in providers) if isinstance(providers, list) and providers else "—"
    rows = [[name, "run" if ran else "not run", str(timestamp), ""] for name, ran in stages]
    rows.append(
        [
            "Models/providers",
            "—",
            str(timestamp),
            f"Models: {model_text}. Providers: {provider_text}. No keys or secrets are included.",
        ]
    )
    return rows


def _body_blocks(body: str) -> list[Block]:
    if not body:
        return []
    blocks = [Block("h3", "Report body")]
    body_blocks = _blocks_from_content(body)
    for block in body_blocks:
        if block.kind == "h2":
            block.kind = "h3"
    blocks.extend(body_blocks)
    return blocks


def _metrics_blocks(
    report: dict[str, Any],
    claims: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    gate: dict[str, Any],
) -> list[Block]:
    blocks: list[Block] = [
        Block("h3", "Key metrics"),
        Block(
            "table",
            "",
            rows=[["Metric", "Value", "Unit", "Source ids"], *_metric_rows(report, claims, citations, gate)],
        ),
        Block("h3", "Charts"),
    ]
    for chart in _chart_specs(report, claims, citations):
        blocks.append(Block("chart", str(chart.get("title") or "Chart"), chart=chart))
    if not _series_from_claims(claims):
        blocks.append(
            Block(
                "note",
                "No numeric series in sources — time-series chart skipped (no time-series or numeric comparison data in the run).",
            )
        )
    blocks.extend(
        [
            Block("h3", "Key findings / matters"),
            Block(
                "table",
                "",
                rows=[["Section", "Finding", "Confidence", "Source ids"], *_findings_rows(claims)],
            ),
        ]
    )
    return blocks


def _proof_blocks(report: dict[str, Any], gate: dict[str, Any], citations: list[dict[str, Any]]) -> list[Block]:
    blocks: list[Block] = [
        Block("h3", "Citation table"),
        Block(
            "table",
            "",
            rows=[
                ["#", "Claim", "Source title", "URL", "Publisher/date", "Quote/snippet", "Validation status"],
                *_citation_rows(report, gate),
            ],
        ),
        Block("h3", "Unsupported claims"),
        Block(
            "table",
            "",
            rows=[["Claim", "Status", "Reasons"], *(_claim_status_rows(gate, {"UNSUPPORTED", "CONFLICTING"}))],
        ),
        Block("h3", "Not verified / needs review"),
        Block(
            "table",
            "",
            rows=[["Claim", "Status", "Reasons"], *(_claim_status_rows(gate, {"NEEDS_REVIEW"}))],
        ),
        Block("h3", "Gate summary"),
        Block("table", "", rows=[["Item", "Value", "Unit"], *_gate_summary_rows(gate)]),
        Block("h3", "Methodology"),
        Block("table", "", rows=[["Stage", "Status", "Timestamp", "Notes"], *_methodology_rows(report, gate)]),
        Block("h3", "Sources"),
    ]
    for src in citations:
        blocks.append(Block("li", source_line(src)))
    return blocks


def build_document(report: dict[str, Any]) -> Doc:
    """Build the three-section report document (same order in every format)."""
    if not isinstance(report, dict):
        report = {}
    gate = _gate(report)
    mode = _mode(report)
    badge_text, badge_color, badge_reason = _badge(report)
    claims = _claims(report)
    citations = _citations(report)
    body = _body_content(report)
    doc = Doc(title=_clean_title(report), sectioned=True)
    doc.meta = [
        f"Date: {_date(report)} | Run id: {_run_id(report, gate)} | Mode: {mode}",
        f"Evidence: {badge_text} — {badge_reason}",
    ]
    blocks: list[Block] = [Block("h2", _SECTION_1)]
    if mode == "OFFLINE-SYNTHETIC":
        blocks.append(Block("banner", _SYNTHETIC_BANNER, color=_AMBER))
    blocks.append(Block("badge", badge_text, color=badge_color))
    blocks.append(Block("h3", "Executive summary"))
    for bullet in _exec_bullets(claims, body):
        blocks.append(Block("li", bullet))
    blocks.append(Block("p", f"Bottom line: {_bottom_line(claims, badge_text)}"))
    blocks.extend(_body_blocks(body))
    blocks.append(Block("h2", _SECTION_2))
    blocks.extend(_metrics_blocks(report, claims, citations, gate))
    blocks.append(Block("h2", _SECTION_3))
    blocks.extend(_proof_blocks(report, gate, citations))
    parsed = parse(report)
    if parsed.images or parsed.media_notes:
        blocks.append(Block("h3", "Attachments"))
        for name, raw in parsed.images:
            blocks.append(Block("image", name, image=(name, raw)))
        for note in parsed.media_notes:
            blocks.append(Block("li", note))
    doc.blocks = blocks
    doc.sources = citations
    doc.claims = claims
    doc.charts = _chart_specs(report, claims, citations)
    return doc


def _markdown_table(rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    header = rows[0]
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    for row in rows[1:]:
        cells = [(row[index] if index < len(row) else "") for index in range(len(header))]
        lines.append("| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |")
    return lines


def _markdown_block(block: Block) -> list[str]:
    if block.kind == "table":
        return _markdown_table(block.rows) + [""]
    if block.kind == "chart":
        chart = block.chart or {}
        lines = [f"### {block.text}", "", "| Label | Value |", "|---|---|"]
        for item in chart.get("data") or []:
            lines.append(f"| {item.get('label', '')} | {item.get('value', '')} |")
        lines += ["", f"_{chart.get('explanation', '')}_", ""]
        return lines
    if block.kind == "image":
        return [f"Embedded image: {block.text}", ""]
    if block.kind in ("h2", "h3"):
        hashes = "#" * int(block.kind[1])
        return ["", f"{hashes} {block.text}", ""] if block.kind == "h2" else [f"### {block.text}", ""]
    if block.kind == "badge":
        return [f"**{block.text}**", ""]
    if block.kind == "banner":
        return [f"> **{block.text}**", ""]
    if block.kind == "note":
        return [f"> {block.text}", ""]
    if block.kind == "li":
        return [f"- {block.text}"]
    return [block.text, ""]


def render_markdown(doc: Doc) -> str:
    out = [f"# {doc.title}", ""]
    out += [f"_{meta}_" for meta in doc.meta] + [""]
    for block in doc.blocks:
        out.extend(_markdown_block(block))
    return "\n".join(out).strip() + "\n"


def _block_to_dict(block: Block) -> dict[str, Any]:
    data: dict[str, Any] = {"kind": block.kind, "text": block.text}
    if block.rows:
        data["rows"] = block.rows
    if block.color:
        data["color"] = list(block.color)
    if block.chart:
        data["chart"] = block.chart
    if block.image:
        data["image_name"] = block.image[0]
    return data


def document_to_dict(doc: Doc) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for block in doc.blocks:
        if block.kind == "h2":
            current = {"heading": block.text, "blocks": []}
            sections.append(current)
        elif current is None:
            current = {"heading": "", "blocks": []}
            sections.append(current)
        assert current is not None
        current["blocks"].append(_block_to_dict(block))
    return {
        "title": doc.title,
        "meta": doc.meta,
        "mode": "OFFLINE-SYNTHETIC" if any(block.kind == "banner" and block.text == _SYNTHETIC_BANNER for block in doc.blocks) else "LIVE",
        "badge": next((block.text for block in doc.blocks if block.kind == "badge"), ""),
        "sections": sections,
    }


def _html_cell(text: str) -> str:
    return escape(str(text))


def _html_table(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    header = "".join(f"<th>{_html_cell(cell)}</th>" for cell in rows[0])
    body = []
    for row in rows[1:]:
        cells = [(row[index] if index < len(row) else "") for index in range(len(rows[0]))]
        body.append("<tr>" + "".join(f"<td>{_html_cell(cell)}</td>" for cell in cells) + "</tr>")
    return f"<table><thead><tr>{header}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _html_chart(block: Block) -> list[str]:
    chart = block.chart or {}
    image = chart_png(chart)
    parts = [f"<h3>{escape(block.text)}</h3>"]
    if image is not None:
        raw = image.getvalue()
        parts.append(f'<img alt="{escape(block.text)}" src="data:image/png;base64,{base64.b64encode(raw).decode("ascii")}">')
    parts.append(f"<p><em>{escape(str(chart.get('explanation') or ''))}</em></p>")
    return parts


def _html_image(block: Block) -> list[str]:
    name, raw = block.image or (block.text, b"")
    parts = [f"<h3>{escape(name)}</h3>"]
    if raw:
        parts.append(f'<img alt="{escape(name)}" src="data:image/png;base64,{base64.b64encode(raw).decode("ascii")}">')
    return parts


def _html_block(block: Block) -> list[str]:
    if block.kind in ("h2", "h3"):
        return [f"<{block.kind}>{escape(block.text)}</{block.kind}>"]
    if block.kind == "badge":
        color = "#146e3c" if block.color == _GREEN else "#b0232d" if block.color == _RED else "#1a1d21"
        return [f'<p><span class="badge" style="color:{color}">{escape(block.text)}</span></p>']
    if block.kind == "banner":
        return [f'<p class="banner"><strong>{escape(block.text)}</strong></p>']
    if block.kind == "note":
        return [f'<p class="note">{escape(block.text)}</p>']
    if block.kind == "p":
        return [f"<p>{escape(block.text)}</p>"]
    if block.kind == "table":
        return [_html_table(block.rows)]
    if block.kind == "chart":
        return _html_chart(block)
    if block.kind == "image":
        return _html_image(block)
    return [f"<p>{escape(block.text)}</p>"]


def render_document_html(doc: Doc) -> str:
    css = ";".join(
        (
            "body{font-family:system-ui,Segoe UI,Arial,sans-serif;line-height:1.45;"
            "max-width:960px;margin:2rem auto;padding:0 1rem;color:#1a1d21}",
            "table{border-collapse:collapse;width:100%;margin:1rem 0;font-size:.9rem}",
            "th,td{border:1px solid #c9ced6;padding:.4rem .5rem;vertical-align:top;text-align:left}",
            "th{background:#eef1f5}",
            ".meta{color:#5a6070;font-size:.9rem}",
            ".badge{font-weight:700;padding:.15rem .4rem;border-radius:.25rem}",
            ".note{background:#fff6e6;border-left:4px solid #d69a00;padding:.5rem .75rem}",
            ".banner{background:#fff0d9;border-left:4px solid #b06a00;padding:.6rem .8rem}",
            "img{max-width:100%}",
        )
    )
    parts = [
        '<!doctype html><html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width,initial-scale=1">',
        f"<title>{escape(doc.title)}</title>",
        f"<style>{css}</style></head><body>",
        f"<h1>{escape(doc.title)}</h1>",
    ]
    parts += [f'<p class="meta">{escape(meta)}</p>' for meta in doc.meta]
    in_list = False
    for block in doc.blocks:
        if block.kind == "li":
            if not in_list:
                parts.append("<ul>")
                in_list = True
            parts.append(f"<li>{escape(block.text)}</li>")
            continue
        if in_list:
            parts.append("</ul>")
            in_list = False
        parts.extend(_html_block(block))
    if in_list:
        parts.append("</ul>")
    parts.append("</body></html>")
    return "\n".join(parts)


# ---------------------------------------------------------------- PDF
_FONT_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
)
_BOLD = {"DejaVuSans.ttf": "DejaVuSans-Bold.ttf", "arial.ttf": "arialbd.ttf", "segoeui.ttf": "segoeuib.ttf"}


# Emoji are missing from normal text fonts (fpdf2 prints '?'); map the ones reports use to text labels
# and drop any other pictographs, so PDFs never show '?' boxes.
_EMOJI_LABELS = {
    "\u2705": "[OK]",
    "\u2714": "[OK]",
    "\u2611": "[OK]",
    "\U0001f7e2": "[OK]",
    "\U0001f7e1": "[~]",
    "\U0001f7e0": "[~]",
    "\u26aa": "[?]",
    "\u2753": "[?]",
    "\u2754": "[?]",
    "\u274c": "[X]",
    "\u2716": "[X]",
    "\U0001f534": "[X]",
    "\u26a0": "[!]",
    "\u2757": "[!]",
    "\U0001f4a1": "*",
    "\U0001f50d": "",
    "\U0001f4c4": "",
    "\U0001f310": "",
    "\u2b50": "*",
    "\u2192": "->",
    "\u2190": "<-",
}
_PICTOGRAPH = re.compile("[\U0001f000-\U0001faff\u2600-\u27bf\u2b00-\u2bff\ufe0e\ufe0f\u200d]")


def pdf_safe_text(s: str) -> str:
    """Replace emoji with short text labels and strip other pictographs (keeps all normal Unicode text)."""
    for emoji, label in _EMOJI_LABELS.items():
        s = s.replace(emoji, label)
    return re.sub(r"[ \t]{2,}", " ", _PICTOGRAPH.sub("", s))


def _font() -> tuple[str | None, str | None]:
    for cand in _FONT_CANDIDATES:
        path = Path(cand)
        if path.is_file():
            bold = path.with_name(_BOLD.get(path.name, path.name))
            return str(path), str(bold if bold.is_file() else path)
    return None, None


def _pdf(doc: Doc) -> bytes:  # noqa: C901 - flat renderer
    try:
        from fpdf import FPDF
    except ImportError as exc:
        raise ExportUnavailable(f"PDF export needs fpdf2: {_INSTALL}") from exc
    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=16)
    pdf.set_margins(18, 18, 18)
    regular, bold = _font()
    family = "Helvetica"
    if regular:
        pdf.add_font("Body", "", regular)
        pdf.add_font("Body", "B", bold or regular)
        family = "Body"

    def txt(s: str) -> str:
        s = pdf_safe_text(s)
        return s if regular else s.encode("latin-1", "replace").decode("latin-1")

    pdf.add_page()
    width = pdf.w - pdf.l_margin - pdf.r_margin

    def write(s: str, size: float, style: str = "", gap: float = 2.0, color: tuple[int, int, int] = (20, 24, 33)) -> None:
        pdf.set_font(family, style, size)
        pdf.set_text_color(*color)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(width, size * 0.5, txt(s), align="L")
        pdf.ln(gap)

    write(doc.title, 18, "B", 3)
    for m in doc.meta:
        write(m, 8.5, "", 0.5, (100, 110, 125))
    pdf.ln(4)
    sizes = {"h1": 15.0, "h2": 13.0, "h3": 11.5}
    for block in doc.blocks:
        if block.kind in sizes:
            pdf.ln(2)
            write(block.text, sizes[block.kind], "B", 1.5, (30, 64, 175))
        elif block.kind == "badge":
            write(block.text, 12, "B", 2, block.color or (20, 24, 33))
        elif block.kind == "banner":
            write(block.text, 11, "B", 3, block.color or _AMBER)
        elif block.kind == "note":
            write(block.text, 9, "", 2, block.color or _MUTED)
        elif block.kind == "chart":
            chart = block.chart or {}
            image = chart_png(chart)
            if image is None:
                continue
            write(str(chart.get("title") or "Chart"), 10, "B", 1)
            pdf.image(image, w=width)
            if chart.get("explanation"):
                write(str(chart["explanation"]), 8.5, "", 2, (90, 95, 105))
            pdf.ln(4)
        elif block.kind == "image":
            name, raw = block.image or (block.text, b"")
            write(name, 10, "B", 1)
            if raw:
                pdf.image(io.BytesIO(raw), w=width)
            pdf.ln(3)
        elif block.kind == "table":
            pdf.set_font(family, "", 8.5)
            pdf.set_text_color(20, 24, 33)
            with pdf.table(text_align="LEFT", line_height=4.2, first_row_as_headings=True) as tbl:
                for row in block.rows:
                    cells = tbl.row()
                    for cell in row:
                        cells.cell(txt(cell))
            pdf.ln(3)
        elif block.kind == "li":
            write("\u2022 " + block.text if regular else "- " + block.text, 10.5, "", 1.0)
        else:
            write(block.text, 10.5, "", 2.5)
    if not doc.sectioned:
        if doc.claims:
            pdf.ln(2)
            write("Claim confidence", 13, "B", 1.5, (30, 64, 175))
            for claim in doc.claims:
                write(claim_line(claim), 9.5, "", 1.0)
        if doc.sources:
            pdf.ln(2)
            write("Sources", 13, "B", 1.5, (30, 64, 175))
            for src in doc.sources:
                write(source_line(src), 9, "", 1.0, (55, 65, 81))
        if doc.charts:
            # Final, dedicated page with real coloured graphs (not text bars).
            pdf.add_page()
            write("Charts & Diagrams", 15, "B", 3, (30, 64, 175))
            for chart in doc.charts:
                image = chart_png(chart)
                if image is None:
                    continue
                write(str(chart.get("title") or "Chart"), 10, "B", 1)
                pdf.image(image, w=width)
                if chart.get("explanation"):
                    write(str(chart["explanation"]), 8.5, "", 2, (90, 95, 105))
                pdf.ln(4)
        if doc.images or doc.media_notes:
            pdf.add_page()
            write("Images & Media", 15, "B", 3, (30, 64, 175))
            for name, raw in doc.images:
                write(name, 10, "B", 1)
                pdf.image(io.BytesIO(raw), w=width)
                pdf.ln(3)
            for note in doc.media_notes:
                write(note, 9, "", 1.5, (55, 65, 81))
    return bytes(pdf.output())


# ---------------------------------------------------------------- DOCX
def _add_page_break(document: Any) -> None:
    """Insert a page break without depending on python-docx's typing state.

    The locked python-docx release leaves ``add_page_break`` unannotated, but the
    optional ``export`` extra is not installed in every environment (CI skips it),
    where ``docx`` then resolves to ``Any``. Casting the method to a typed callable
    keeps strict MyPy clean in both cases without a ``type: ignore`` that becomes
    unused when the extra is absent.
    """
    cast("Callable[[], None]", document.add_page_break)()


def _docx(doc: Doc) -> bytes:  # noqa: C901 - flat renderer
    try:
        import docx
    except ImportError as exc:
        raise ExportUnavailable(f"DOCX export needs python-docx: {_INSTALL}") from exc
    from docx.shared import Inches, RGBColor

    out = docx.Document()
    out.add_heading(doc.title, level=0)
    for m in doc.meta:
        out.add_paragraph().add_run(m).italic = True
    for block in doc.blocks:
        if block.kind.startswith("h"):
            out.add_heading(block.text, level=min(int(block.kind[1]), 3))
        elif block.kind == "badge":
            paragraph = out.add_paragraph()
            run = paragraph.add_run(block.text)
            run.bold = True
            if block.color:
                run.font.color.rgb = RGBColor(*block.color)
        elif block.kind == "banner":
            paragraph = out.add_paragraph()
            run = paragraph.add_run(block.text)
            run.bold = True
            if block.color:
                run.font.color.rgb = RGBColor(*block.color)
        elif block.kind == "note":
            paragraph = out.add_paragraph()
            run = paragraph.add_run(block.text)
            run.italic = True
        elif block.kind == "chart":
            chart = block.chart or {}
            image = chart_png(chart)
            if image is None:
                continue
            out.add_picture(image, width=Inches(6))
            out.add_paragraph(str(chart.get("title") or "Chart"))
            if chart.get("explanation"):
                out.add_paragraph(str(chart["explanation"]))
        elif block.kind == "image":
            name, raw = block.image or (block.text, b"")
            out.add_paragraph(name)
            if raw:
                out.add_picture(io.BytesIO(raw), width=Inches(6))
        elif block.kind == "table":
            tbl = out.add_table(rows=0, cols=len(block.rows[0]))
            tbl.style = "Light Grid Accent 1"
            for row in block.rows:
                for cell, value in zip(tbl.add_row().cells, row):
                    cell.text = value
        elif block.kind == "li":
            out.add_paragraph(block.text, style="List Bullet")
        else:
            out.add_paragraph(block.text)
    if not doc.sectioned:
        if doc.claims:
            out.add_heading("Claim confidence", level=1)
            table = out.add_table(rows=1, cols=2)
            table.style = "Light Grid Accent 1"
            table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Confidence", "Claim"
            for claim in doc.claims:
                row = table.add_row().cells
                row[0].text = f"{int(round(float(claim.get('confidence', 0)) * 100))}%"
                row[1].text = _plain(str(claim.get("text", "")))
        if doc.sources:
            out.add_heading("Sources", level=1)
            for src in doc.sources:
                out.add_paragraph(source_line(src), style="List Number")
        if doc.charts:
            _add_page_break(out)
            out.add_heading("Charts & Diagrams", level=1)
            for chart in doc.charts:
                image = chart_png(chart)
                if image is None:
                    continue
                out.add_picture(image, width=Inches(6))
                out.add_paragraph(str(chart.get("title") or "Chart"))
                if chart.get("explanation"):
                    out.add_paragraph(str(chart["explanation"]))
        if doc.images or doc.media_notes:
            _add_page_break(out)
            out.add_heading("Images & Media", level=1)
            for name, raw in doc.images:
                out.add_paragraph(name)
                out.add_picture(io.BytesIO(raw), width=Inches(6))
            for note in doc.media_notes:
                out.add_paragraph(note)
    buf = io.BytesIO()
    out.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- PPTX
def _chunks(items: list[str], size: int) -> list[list[str]]:
    return [items[i : i + size] for i in range(0, len(items), size)] or [[]]


def _pptx(doc: Doc) -> bytes:  # noqa: C901 - flat renderer
    try:
        from pptx import Presentation
        from pptx.dml.color import RGBColor
        from pptx.util import Inches, Pt
    except ImportError as exc:
        raise ExportUnavailable(f"PPTX export needs python-pptx: {_INSTALL}") from exc
    # python-pptx ships no type information for RGBColor; an Any-typed factory
    # keeps this call typed without suppressing mypy diagnostics.
    rgb: Any = RGBColor
    prs = Presentation()
    first = prs.slides.add_slide(prs.slide_layouts[0])
    first.shapes.title.text = doc.title
    first.placeholders[1].text = "\n".join(doc.meta)

    def bullets(title: str, lines: list[str], size: int = 16) -> None:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = title
        frame = slide.placeholders[1].text_frame
        frame.word_wrap = True
        for i, line in enumerate(lines):
            para = frame.paragraphs[0] if i == 0 else frame.add_paragraph()
            para.text = line if len(line) <= 260 else line[:257].rstrip() + "..."
            para.font.size = Pt(size)

    def badge_slide(block: Block) -> None:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = "Evidence status"
        box = slide.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(1.2))
        frame = box.text_frame
        frame.word_wrap = True
        para = frame.paragraphs[0]
        run = para.add_run()
        run.text = block.text
        run.font.size = Pt(28)
        run.font.bold = True
        if block.color:
            run.font.color.rgb = rgb(*block.color)

    def chart_slide(chart: dict[str, Any]) -> None:
        image = chart_png(chart)
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = str(chart.get("title") or "Chart")
        if image is not None:
            slide.shapes.add_picture(image, Inches(0.7), Inches(1.4), width=Inches(8.5))
        if chart.get("explanation"):
            box = slide.shapes.add_textbox(Inches(0.7), Inches(6.4), Inches(8.5), Inches(0.9))
            box.text_frame.text = str(chart["explanation"])

    def image_slide(name: str, raw: bytes) -> None:
        slide = prs.slides.add_slide(prs.slide_layouts[5])
        slide.shapes.title.text = name
        slide.shapes.add_picture(io.BytesIO(raw), Inches(1.0), Inches(1.4), width=Inches(8.0))

    def flush_heading(title: str, blocks: list[Block]) -> None:
        lines: list[str] = []
        for block in blocks:
            if block.kind == "table":
                lines.extend(" | ".join(row) for row in block.rows[1:])
            elif block.kind in ("note", "banner", "badge"):
                lines.append(block.text)
            else:
                lines.append(block.text)
        for n, part in enumerate(_chunks(lines, 6)):
            bullets(title if n == 0 else f"{title} (cont.)", part, 14)

    index = 0
    while index < len(doc.blocks):
        block = doc.blocks[index]
        if block.kind in ("chart", "image"):
            if block.kind == "chart":
                chart_slide(block.chart or {})
            else:
                name, raw = block.image or (block.text, b"")
                if raw:
                    image_slide(name, raw)
            index += 1
            continue
        if block.kind.startswith("h"):
            title = block.text
            index += 1
            grouped: list[Block] = []
            while index < len(doc.blocks) and not doc.blocks[index].kind.startswith("h"):
                current = doc.blocks[index]
                if current.kind == "badge":
                    badge_slide(current)
                elif current.kind == "chart":
                    chart_slide(current.chart or {})
                elif current.kind == "image":
                    name, raw = current.image or (current.text, b"")
                    if raw:
                        image_slide(name, raw)
                else:
                    grouped.append(current)
                index += 1
            if grouped:
                flush_heading(title, grouped)
            else:
                # Section divider: keep the heading even when the content lives
                # in the following H3 subsections.
                bullets(title, [], 14)
            continue
        # Content before any heading (should not normally occur).
        grouped = [block]
        index += 1
        while index < len(doc.blocks) and not doc.blocks[index].kind.startswith("h"):
            current = doc.blocks[index]
            if current.kind == "badge":
                badge_slide(current)
            elif current.kind == "chart":
                chart_slide(current.chart or {})
            elif current.kind == "image":
                name, raw = current.image or (current.text, b"")
                if raw:
                    image_slide(name, raw)
            else:
                grouped.append(current)
            index += 1
        if grouped:
            flush_heading("Report", grouped)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
