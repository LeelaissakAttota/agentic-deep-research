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
from pathlib import Path
from typing import Any, cast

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
    kind: str  # "h1" | "h2" | "h3" | "p" | "li" | "table"
    text: str
    rows: list[list[str]] = field(default_factory=list)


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
    if fmt == "json":
        return json.dumps(report, indent=2, ensure_ascii=False, default=str).encode("utf-8")
    if fmt == "md":
        return to_markdown(report).encode("utf-8")
    if fmt == "html":
        from deep_research.assistant.share import render_html

        return render_html(report).encode("utf-8")
    renderer = {"pdf": _pdf, "docx": _docx, "pptx": _pptx}[fmt]
    return renderer(parse(report))


def block_text(block: Block) -> str:
    return block.text if block.kind != "table" else "\n".join(" | ".join(r) for r in block.rows)


def to_markdown(report: dict[str, Any]) -> str:
    doc = parse(report)
    out = [f"# {doc.title}", ""]
    out += [f"_{m}_" for m in doc.meta] + [""]
    out.append(str(report.get("content") or "").strip())
    if doc.claims:
        out += ["", "## Claim confidence", ""] + [f"- {claim_line(c)}" for c in doc.claims]
    return "\n".join(out).strip() + "\n"


def export_filename(report: dict[str, Any], fmt: str, run_id: str | None = None) -> str:
    stem = re.sub(r"[^A-Za-z0-9]+", "-", str(report.get("title") or "report")).strip("-").lower()[:60] or "report"
    stem = stem.removeprefix("research-report-") or stem
    return f"{stem}{'-' + run_id[:8] if run_id else ''}.{FORMATS[fmt][1]}"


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
    out = docx.Document()
    out.add_heading(doc.title, level=0)
    for m in doc.meta:
        out.add_paragraph().add_run(m).italic = True
    for block in doc.blocks:
        if block.kind.startswith("h"):
            out.add_heading(block.text, level=min(int(block.kind[1]), 3))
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
        from docx.shared import Inches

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
        from docx.shared import Inches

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
        from pptx.util import Pt
    except ImportError as exc:
        raise ExportUnavailable(f"PPTX export needs python-pptx: {_INSTALL}") from exc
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

    sections: list[tuple[str, list[str]]] = []
    for block in doc.blocks:
        if block.kind.startswith("h") or not sections:
            sections.append((block.text if block.kind.startswith("h") else "Summary", []))
            if block.kind.startswith("h"):
                continue
        if block.kind == "table":
            sections[-1][1].extend(" | ".join(c for c in row if c) for row in block.rows[1:])
        else:
            sections[-1][1].append(block.text)
    for title, lines in sections:
        for n, part in enumerate(_chunks(lines, 3)):
            if part:
                bullets(title if n == 0 else f"{title} (cont.)", part, 14)
    if doc.claims:
        for n, part in enumerate(_chunks([claim_line(c) for c in doc.claims], 6)):
            bullets("Claim confidence" if n == 0 else "Claim confidence (cont.)", part, 13)
    if doc.sources:
        for n, part in enumerate(_chunks([source_line(s) for s in doc.sources], 7)):
            bullets("Sources" if n == 0 else "Sources (cont.)", part, 11)
    if doc.charts:
        from pptx.util import Inches

        for chart in doc.charts:
            image = chart_png(chart)
            if image is None:
                continue
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            slide.shapes.title.text = str(chart.get("title") or "Chart")
            slide.shapes.add_picture(image, Inches(0.7), Inches(1.4), width=Inches(8.5))
            if chart.get("explanation"):
                box = slide.shapes.add_textbox(Inches(0.7), Inches(6.4), Inches(8.5), Inches(0.9))
                box.text_frame.text = str(chart["explanation"])
    if doc.images or doc.media_notes:
        for name, raw in doc.images:
            slide = prs.slides.add_slide(prs.slide_layouts[5])
            slide.shapes.title.text = name
            slide.shapes.add_picture(io.BytesIO(raw), Inches(1.0), Inches(1.4), width=Inches(8.0))
        if doc.media_notes:
            bullets("Images & Media", doc.media_notes, 13)
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()
