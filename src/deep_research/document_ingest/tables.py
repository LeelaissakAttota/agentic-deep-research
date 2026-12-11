"""Table structure extraction from native text, with captions and separate interpretation."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from deep_research.document_ingest.extract import page_lines
from deep_research.document_ingest.models import Bbox, Table

_CAPTION = re.compile(r"^(Table|Tab\.?)\s*(\d+)", re.I)
_PIPE_ROW = re.compile(r"\|")
_SPACE_COLUMNS = re.compile(r"\s{2,}")


@dataclass(frozen=True)
class _Draft:
    page: int
    start_page: int
    rows: tuple[tuple[str, ...], ...]
    bbox: Bbox | None
    caption: str | None
    caption_page: int | None
    confidence: float


def _cells(line: str) -> tuple[str, ...] | None:
    if _PIPE_ROW.search(line):
        cells = tuple(part.strip() for part in line.strip().strip("|").split("|"))
        if len(cells) >= 2 and any(cells):
            return cells
        return None
    cells = tuple(part.strip() for part in _SPACE_COLUMNS.split(line.strip()) if part.strip())
    if len(cells) >= 2 and all(re.fullmatch(r"[\w./%+-]+", cell) for cell in cells):
        return cells
    return None


def _caption_before(lines: list[tuple[Bbox, str]], start: int) -> tuple[str | None, int | None]:
    for index in range(start - 1, max(-1, start - 4), -1):
        text = lines[index][1].strip()
        if _CAPTION.match(text):
            return text[:500], index
    return None, None


def extract_tables(reader: Any, doc_id: str) -> tuple[Table, ...]:
    """Find pipe/whitespace tables, associate captions and merge cross-page continuations."""

    drafts: list[_Draft] = []
    for number, page in enumerate(reader.pages, 1):
        lines = page_lines(page)
        current: list[tuple[str, ...]] = []
        start = 0
        bounds: list[Bbox] = []
        for index, (bbox, text) in enumerate(lines):
            cells = _cells(text)
            if cells is not None:
                if not current:
                    start = index
                current.append(cells)
                bounds.append(bbox)
                continue
            if current:
                caption, caption_page_index = _caption_before(lines, start)
                drafts.append(
                    _Draft(
                        page=number,
                        start_page=number,
                        rows=tuple(current),
                        bbox=(min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds)),
                        caption=caption,
                        caption_page=number if caption_page_index is not None else None,
                        confidence=0.9 if any("|" in lines[i][1] for i in range(start, index)) else 0.6,
                    )
                )
                current, bounds = [], []
        if current:
            caption, caption_page_index = _caption_before(lines, start)
            drafts.append(
                _Draft(
                    page=number,
                    start_page=number,
                    rows=tuple(current),
                    bbox=(min(b[0] for b in bounds), min(b[1] for b in bounds), max(b[2] for b in bounds), max(b[3] for b in bounds)),
                    caption=caption,
                    caption_page=number if caption_page_index is not None else None,
                    confidence=0.9,
                )
            )

    merged: list[_Draft] = []
    for draft in drafts:
        key = _CAPTION.match(draft.caption or "") or _CAPTION.match("")
        label = key.group(0).lower() if key and draft.caption else ""
        if merged and label and merged[-1].page + 1 == draft.page and label in (merged[-1].caption or "").lower():
            previous = merged[-1]
            merged[-1] = _Draft(
                page=draft.page,
                start_page=previous.start_page,
                rows=previous.rows + draft.rows,
                bbox=previous.bbox,
                caption=previous.caption,
                caption_page=previous.caption_page,
                confidence=min(previous.confidence, draft.confidence),
            )
        else:
            merged.append(draft)

    tables: list[Table] = []
    for index, draft in enumerate(merged, 1):
        tables.append(
            Table(
                doc_id=doc_id,
                page=draft.page,
                table_id=f"{doc_id}:tab{index}",
                cells=draft.rows,
                page_span=(draft.start_page, draft.page),
                bbox=draft.bbox,
                caption=draft.caption,
                caption_page=draft.caption_page,
                caption_confidence=0.9 if draft.caption else 0.0,
                association_method="nearest_above" if draft.caption else "none",
                extraction_method="heuristic_text",
                confidence=draft.confidence,
                interpretation=None,
            )
        )
    return tuple(tables)
