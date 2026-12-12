"""Report structure v2: three sections in every format, synthetic banner, honest chart skips."""

from __future__ import annotations

import asyncio
import html
import io
import json
from collections.abc import Callable
from uuid import UUID, uuid4

import pytest

from deep_research.core.agents.report_agent import DeterministicReportAgent
from deep_research.demo.sources import demo_live_findings, load_demo_sources
from deep_research.evidence.claim import Claim
from deep_research.export import build_document, export_report

SECTION_1 = "Section 1 — Title & Summary"
SECTION_2 = "Section 2 — Charts & Key Metrics"
SECTION_3 = "Section 3 — Proof of Evidence"
SYNTHETIC_BANNER = "Synthetic demo content — not real research."
OBJECTIVE = "Assess reliability considerations for grid-scale battery storage"


def _build_demo_report() -> dict:
    """Run the existing offline fixture through the real report agent + gate."""

    async def _run() -> dict:
        from deep_research.domain.research.research_state import ResearchState

        state = ResearchState(request_id=uuid4())
        state.metadata["objective"] = OBJECTIVE
        findings = demo_live_findings(OBJECTIVE)
        state.metadata["live_findings"] = findings
        claims = []
        for index, entry in enumerate(load_demo_sources()):
            source = findings[0]["sources"][index]
            evidence_ids = list(source.get("evidence_ids") or [])
            claims.append(Claim(text=str(entry["claim"]), supported_by=evidence_ids, confidence=0.8))
            if source.get("source_id"):
                state.consulted_sources.append(UUID(source["source_id"]))
            for evidence_id in evidence_ids:
                state.gathered_evidence.append(UUID(evidence_id))
        return await DeterministicReportAgent(synthetic=True).generate_report(
            state,
            {"claims": claims, "summary": " ".join(claim.text for claim in claims)},
        )

    return asyncio.run(_run())


@pytest.fixture(scope="module")
def demo_report() -> dict:
    return _build_demo_report()


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader

    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)


def _docx_text(data: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(data))
    parts = [paragraph.text for paragraph in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                parts.append(cell.text)
    return "\n".join(parts)


def _pptx_text(data: bytes) -> str:
    from pptx import Presentation

    presentation = Presentation(io.BytesIO(data))
    parts: list[str] = []
    for slide in presentation.slides:
        for shape in slide.shapes:
            if shape.has_text_frame:
                parts.append(shape.text_frame.text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    for cell in row.cells:
                        parts.append(cell.text)
    return "\n".join(parts)


TEXT_FORMATS = ("html", "md", "json")
BINARY_FORMATS = ("pdf", "docx", "pptx")
FORMATS = BINARY_FORMATS + TEXT_FORMATS
# The mandatory validate job installs test/dashboard extras but not the `export`
# extra, so only the binary renderers are gated (as test_export.py does).
_BINARY_EXPORT_MODULES = {"pdf": "fpdf", "docx": "docx", "pptx": "pptx"}


@pytest.fixture(scope="module")
def text_exports(demo_report: dict) -> dict[str, bytes]:
    """Text renderers need no optional extra: these always run in validate."""
    return {fmt: export_report(demo_report, fmt) for fmt in TEXT_FORMATS}


@pytest.fixture(scope="module")
def binary_exports(demo_report: dict) -> Callable[[str], bytes]:
    cache: dict[str, bytes] = {}

    def _get(fmt: str) -> bytes:
        if fmt not in cache:
            pytest.importorskip(_BINARY_EXPORT_MODULES[fmt])
            cache[fmt] = export_report(demo_report, fmt)
        return cache[fmt]

    return _get


def _export(fmt: str, text_exports: dict[str, bytes], binary_exports: Callable[[str], bytes]) -> bytes:
    return text_exports[fmt] if fmt in TEXT_FORMATS else binary_exports(fmt)


def _format_text(data: bytes, fmt: str) -> str:
    if fmt == "pdf":
        return _pdf_text(data)
    if fmt == "docx":
        return _docx_text(data)
    if fmt == "pptx":
        return _pptx_text(data)
    if fmt == "json":
        return json.dumps(json.loads(data), ensure_ascii=False)
    if fmt == "html":
        return html.unescape(data.decode("utf-8"))
    return data.decode("utf-8")


@pytest.mark.parametrize("fmt", FORMATS)
def test_every_format_has_three_sections_in_order(text_exports: dict[str, bytes], binary_exports: Callable[[str], bytes], fmt: str) -> None:
    text = _format_text(_export(fmt, text_exports, binary_exports), fmt)
    positions = [text.find(heading) for heading in (SECTION_1, SECTION_2, SECTION_3)]
    assert all(position >= 0 for position in positions), (fmt, positions)
    assert positions == sorted(positions), fmt


@pytest.mark.parametrize("fmt", FORMATS)
def test_offline_banner_in_every_format(text_exports: dict[str, bytes], binary_exports: Callable[[str], bytes], fmt: str) -> None:
    assert SYNTHETIC_BANNER in _format_text(_export(fmt, text_exports, binary_exports), fmt), fmt


def test_title_is_the_users_question(demo_report: dict) -> None:
    doc = build_document(demo_report)
    assert doc.title == OBJECTIVE
    assert not doc.title.startswith("Research Report:")


def test_gate_summary_displays_gate_counts(demo_report: dict) -> None:
    doc = build_document(demo_report)
    gate = demo_report["publication"]
    counts = gate["counts"]
    text = "\n".join(" | ".join(row) for block in doc.blocks if block.kind == "table" for row in block.rows)
    assert f"{counts['citations_valid']} of {counts['citations_total']}" in text
    assert f"{counts['claims_supported']} of {counts['claims_total']}" in text
    assert "BLOCKED" in text
    assert gate["verified"] is False


@pytest.mark.parametrize("fmt", FORMATS)
def test_time_series_chart_is_skipped_not_faked(
    text_exports: dict[str, bytes],
    binary_exports: Callable[[str], bytes],
    demo_report: dict,
    fmt: str,
) -> None:
    doc = build_document(demo_report)
    assert all((block.chart or {}).get("id") != "numeric_series" for block in doc.blocks if block.kind == "chart")
    note = "No numeric series in sources"
    assert note in _format_text(_export(fmt, text_exports, binary_exports), fmt), fmt


def test_verdict_chart_is_not_duplicated(demo_report: dict) -> None:
    doc = build_document(demo_report)
    titles = [chart.get("title") for chart in doc.charts]
    assert titles.count("Claims by verification verdict") == 1
    assert "Claim verification verdicts" not in titles


def test_no_data_has_no_charts_and_shows_skip_note() -> None:
    report = {
        "title": "Research Report: Empty demonstration",
        "content": "## Findings\n\nNo citations were retrieved.\n",
        "citations": [],
        "claim_scores": [],
    }
    doc = build_document(report)
    assert doc.charts == []
    assert not [block for block in doc.blocks if block.kind == "chart"]
    assert any(block.kind == "note" and "No numeric series in sources" in block.text for block in doc.blocks)
    markdown = export_report(report, "md").decode()
    assert "No numeric series in sources" in markdown
    assert "| Label | Value |" not in markdown
