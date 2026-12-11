import io
import zipfile

import pytest

from deep_research.export import FORMATS, chart_png, export_filename, export_report, parse, to_markdown

REPORT = {
    "title": "Research Report: Do coral reefs recover?",
    "content": "## Findings\n\nReefs **can** recover in 10-15 years [1].\n\n- Bleaching 2024 [2]\n\n"
    "| Area | Effect |\n|---|---|\n| GBR | severe [1] |\n\n## Sources\n\n1. x\n",
    "citations": [
        {"number": 1, "url": "https://www.noaa.gov/a", "title": "NOAA"},
        {"number": 2, "url": "https://example.org/b", "title": "Blog"},
    ],
    "claim_scores": [{"text": "Reefs can recover in 10-15 years [1].", "confidence": 0.82}],
    "models_used": ["free/model:free"],
}


def test_parse_blocks_tables_and_strips_sources_section() -> None:
    doc = parse(REPORT)
    kinds = [b.kind for b in doc.blocks]
    assert kinds == ["h2", "p", "li", "table"]
    assert doc.blocks[1].text == "Reefs can recover in 10-15 years [1]."
    assert doc.blocks[3].rows == [["Area", "Effect"], ["GBR", "severe [1]"]]
    assert len(doc.sources) == 2 and doc.claims


@pytest.mark.parametrize("fmt", ["pdf", "docx", "pptx"])
def test_binary_exports_are_valid_files(fmt: str) -> None:
    pytest.importorskip({"pdf": "fpdf", "docx": "docx", "pptx": "pptx"}[fmt])
    data = export_report(REPORT, fmt)
    if fmt == "pdf":
        assert data.startswith(b"%PDF-") and len(data) > 1000
    else:
        names = zipfile.ZipFile(io.BytesIO(data)).namelist()
        assert ("word/document.xml" if fmt == "docx" else "ppt/presentation.xml") in names


def test_docx_and_pptx_contain_report_text() -> None:
    docx = pytest.importorskip("docx")
    pptx = pytest.importorskip("pptx")
    d = docx.Document(io.BytesIO(export_report(REPORT, "docx")))
    text = "\n".join(p.text for p in d.paragraphs)
    assert "Reefs can recover" in text and "NOAA - https://www.noaa.gov/a" in text
    prs = pptx.Presentation(io.BytesIO(export_report(REPORT, "pptx")))
    slide_text = " ".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
    assert "Do coral reefs recover" in slide_text and "82%" in slide_text


def test_saved_charts_become_coloured_images_in_exports() -> None:
    pytest.importorskip("fpdf")
    pytest.importorskip("docx")
    report = {
        **REPORT,
        "charts": [
            {
                "id": "verification",
                "title": "Claim verification verdicts",
                "unit": "claims",
                "data": [{"label": "Supported", "value": 7}, {"label": "Unverified", "value": 52}],
            },
            {
                "id": "domains",
                "title": "Sources by domain",
                "unit": "sources",
                "data": [{"label": "doi.org", "value": 13}, {"label": "arxiv.org", "value": 1}],
            },
        ],
    }
    doc = parse(report)
    assert len(doc.charts) == 2
    png = chart_png(doc.charts[0])
    assert png is not None and png.getvalue().startswith(b"\x89PNG")

    assert len(export_report(report, "pdf")) > len(export_report(REPORT, "pdf"))
    names = zipfile.ZipFile(io.BytesIO(export_report(report, "docx"))).namelist()
    assert any(name.startswith("word/media/") for name in names)


def test_advisory_pie_donut_charts_and_bad_values() -> None:
    report = {
        **REPORT,
        "verification": {"counts": {"supported": 7, "unverified": 52}},
        "source_credibility": {"summary": {"sources_reviewed": 20, "well_supported": 15, "limited": 0, "insufficient_metadata": 5}},
        "freshness": {"summary": {"fresh": 5, "stale": 10, "undated": 5}},
        "grounding": {"summary": {"supported": 6, "contradicted": 4, "unverified": 25}},
        "charts": [
            {
                "id": "section_citations",
                "title": "Citations per section",
                "unit": "citations",
                "data": [{"label": "A", "value": 3}, {"label": "B", "value": 7}],
            }
        ],
    }
    doc = parse(report)
    kinds = {c.get("kind") for c in doc.charts}
    assert {"pie", "donut", "bar", "line"} <= kinds
    for chart in doc.charts:
        if chart.get("kind") in ("pie", "donut"):
            assert chart.get("explanation")
            png = chart_png(chart)
            assert png is not None and png.getvalue().startswith(b"\x89PNG")
    # Malformed values are ignored, never crash an export.
    assert chart_png({"title": "broken", "data": [{"label": "x", "value": "x"}]}) is None


def test_image_is_embedded_and_video_keeps_only_its_link() -> None:
    import base64

    from PIL import Image

    pytest.importorskip("fpdf")
    buf = io.BytesIO()
    Image.new("RGB", (40, 40), (200, 30, 30)).save(buf, format="PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    report = {
        **REPORT,
        "attachments": [
            {"kind": "image", "name": "evidence.png", "data": data_url},
            {"kind": "video", "name": "walkthrough.mp4", "url": "https://example.org/walkthrough.mp4"},
        ],
    }
    doc = parse(report)
    assert len(doc.images) == 1 and doc.images[0][0] == "evidence.png"
    assert doc.media_notes and "https://example.org/walkthrough.mp4" in doc.media_notes[0]
    assert len(export_report(report, "pdf")) > len(export_report(REPORT, "pdf"))


def test_json_markdown_and_names() -> None:
    assert b'"title"' in export_report(REPORT, "json")
    md = to_markdown(REPORT)
    assert md.startswith("# Do coral reefs recover?") and "82%" in md
    for heading in ("Section 1 — Title & Summary", "Section 2 — Charts & Key Metrics", "Section 3 — Proof of Evidence"):
        assert heading in md
    assert export_filename(REPORT, "pdf", "abcdef123456") == "do-coral-reefs-recover-abcdef12.pdf"
    assert set(FORMATS) == {"pdf", "docx", "pptx", "json", "md", "html"}
    with pytest.raises(ValueError):
        export_report(REPORT, "exe")


def test_pdf_safe_text_maps_emoji_to_labels():
    from deep_research.export import pdf_safe_text

    assert (
        pdf_safe_text("✅ supported, 🟡 partial, ❌ contradicted, ⚪ unsupported")
        == "[OK] supported, [~] partial, [X] contradicted, [?] unsupported"
    )
    assert pdf_safe_text("Café 🦄 naïve — ok") == "Café naïve — ok"


def test_pdf_with_emoji_has_no_missing_glyph_warning(caplog):
    import logging

    import pytest

    pytest.importorskip("fpdf")
    from deep_research.export import export_report

    report = {"title": "T", "content": "## Verification\n- ✅ supported claim\n- 🟡 partial claim", "citations": []}
    with caplog.at_level(logging.WARNING):
        data = export_report(report, "pdf")
    assert data.startswith(b"%PDF") and "missing the following glyphs" not in caplog.text
