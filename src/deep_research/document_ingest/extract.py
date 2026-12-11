"""Native PDF extraction: ordered text, headings/sections, page numbers, links, equations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from deep_research.document_ingest.models import Bbox, Block, EQUATION, Link, NATIVE, Page

_HEADING = re.compile(r"^(?:#{1,6}\s+|\d+(?:\.\d+)*\s+)(.+)$")
_PAGE_NUMBER = re.compile(r"^\d{1,4}$")
_EQUATION = re.compile(r"[=∑√∫≤≥]|\\frac|\^\d")


@dataclass(frozen=True)
class NativeExtraction:
    blocks: tuple[Block, ...]
    pages: tuple[Page, ...]
    links: tuple[Link, ...]


def _fragments(page: Any) -> list[tuple[float, float, str]]:
    found: list[tuple[float, float, str]] = []

    def visitor(text: str, cm: Any, tm: Any, font_dict: Any, font_size: Any) -> None:
        value = text.strip()
        if not value:
            return
        try:
            x, y = float(tm[4]), float(tm[5])
        except (TypeError, ValueError, IndexError):
            x, y = 0.0, 0.0
        found.append((x, y, value))

    try:
        page.extract_text(visitor_text=visitor)
    except Exception:
        found = []
    if not found:
        # Fallback: plain text with synthetic coordinates; still ordered and page-tagged.
        try:
            plain = str(page.extract_text() or "")
        except Exception:
            plain = ""
        for index, line in enumerate(plain.splitlines()):
            if line.strip():
                found.append((72.0, 720.0 - index * 14.0, line.strip()))
    return found


def _ordered_lines(fragments: list[tuple[float, float, str]], vertical: bool = False) -> list[tuple[Bbox, str]]:
    """Group text fragments into reading-order lines (rotation- and column-aware)."""

    def primary(item: tuple[float, float, str]) -> float:
        return item[0] if vertical else item[1]

    def secondary(item: tuple[float, float, str]) -> float:
        return item[1] if vertical else item[0]

    grouped: list[tuple[float, list[tuple[float, float, str]]]] = []
    for item in sorted(fragments, key=lambda f: (-primary(f), secondary(f))):
        if grouped and abs(primary(item) - grouped[-1][0]) <= 3.0:
            grouped[-1][1].append(item)
        else:
            grouped.append((primary(item), [item]))
    rows: list[tuple[float, list[tuple[float, float, str]]]] = []
    for _, items in grouped:
        items.sort(key=secondary)
        xs = [f[0] for f in items]
        ys = [f[1] for f in items]
        bbox: Bbox = (min(xs), min(ys), max(xs), max(ys))
        rows.append((bbox[1] if vertical else bbox[0], items))

    # Two-column heuristic: a single wide gap in the line-start coordinate splits columns.
    starts = sorted({round(pos, 1) for pos, _ in rows})
    gap = 0.0
    split = 0.0
    for left, right in zip(starts, starts[1:]):
        if right - left > gap:
            gap, split = right - left, (left + right) / 2
    if gap > 120.0 and len(rows) >= 4:
        rows.sort(key=lambda row: (0 if row[0] < split else 1, -row[0]))
    return [(_bounds(items), " ".join(f[2] for f in items)) for _, items in rows]


def _bounds(items: list[tuple[float, float, str]]) -> Bbox:
    xs = [f[0] for f in items]
    ys = [f[1] for f in items]
    return (min(xs), min(ys), max(xs), max(ys))


def _split_columns(
    fragments: list[tuple[float, float, str]],
) -> tuple[list[tuple[float, float, str]], list[tuple[float, float, str]]] | None:
    """Split two-column pages at a wide, well-populated x gap (not a lone page number)."""

    xs = sorted({round(item[0], 1) for item in fragments})
    gap, split = 0.0, 0.0
    for left, right in zip(xs, xs[1:]):
        if right - left > gap:
            gap, split = right - left, (left + right) / 2
    if gap <= 120.0:
        return None
    first = [item for item in fragments if item[0] < split]
    second = [item for item in fragments if item[0] >= split]
    if len(first) >= 2 and len(second) >= 2:
        return first, second
    return None


def page_lines(page: Any, rotation: int = 0) -> list[tuple[Bbox, str]]:
    """Ordered ``(bbox, text)`` lines for one page (shared with figure/table caption association)."""

    fragments = _fragments(page)
    vertical = rotation in (90, 270)
    if not vertical:
        columns = _split_columns(fragments)
        if columns:
            return _ordered_lines(columns[0]) + _ordered_lines(columns[1])
    return _ordered_lines(fragments, vertical=vertical)


def _is_heading(line: str) -> bool:
    match = _HEADING.match(line)
    if match:
        title = match.group(1).strip()
        return bool(title) and len(title) <= 120 and not title.endswith((".", ",", ";", ":"))
    if _EQUATION.search(line) or len(line) > 100 or line.rstrip().endswith((".", ",", ";", ":")):
        return False
    words = line.split()
    return bool(words) and len(words) <= 8 and bool(words[0][:1].isupper())


def _is_equation(line: str) -> bool:
    return len(line) <= 200 and bool(_EQUATION.search(line)) and bool(re.search(r"[A-Za-z0-9]", line))


def _links(page: Any, number: int) -> tuple[Link, ...]:
    out: list[Link] = []
    try:
        annotations = page.get("/Annots") or []
    except Exception:
        return ()
    for ref in annotations:
        try:
            obj = ref.get_object()
            if str(obj.get("/Subtype") or "") != "/Link":
                continue
            action = obj.get("/A")
            uri = "" if action is None else str(action.get_object().get("/URI") or "")
            if not uri:
                continue
            rect = obj.get("/Rect")
            bounds: Bbox | None = None
            if rect is not None and len(rect) == 4:
                bounds = tuple(float(v) for v in rect)  # type: ignore[assignment]
            out.append(Link(page=number, uri=uri, rect=bounds))
        except Exception:
            continue
    return tuple(out)


def extract_native(reader: Any, doc_id: str) -> NativeExtraction:
    """Extract ordered text blocks from every page of an unlocked PDF."""

    blocks: list[Block] = []
    pages: list[Page] = []
    links: list[Link] = []
    ord_index = 0
    for number, page in enumerate(reader.pages, 1):
        try:
            rotation = int(page.get("/Rotate") or 0) % 360
        except Exception:
            rotation = 0
        lines = page_lines(page, rotation)
        section = ""
        detected_number: str | None = None
        image_refs: tuple[str, ...] = ()
        for bbox, line in lines:
            if not line:
                continue
            if _PAGE_NUMBER.fullmatch(line):
                detected_number = line
                continue
            if _is_heading(line):
                section = line
                method, confidence = NATIVE, 1.0
            elif _is_equation(line):
                method, confidence = EQUATION, 0.9
            else:
                method, confidence = NATIVE, 1.0
            blocks.append(
                Block(
                    doc_id=doc_id,
                    page=number,
                    ord=ord_index,
                    section=section,
                    text=line,
                    extraction_method=method,
                    bbox=bbox,
                    confidence=confidence,
                    provenance={"source": "pypdf_native", "page": str(number)},
                )
            )
            ord_index += 1
        pages.append(
            Page(
                number=number,
                rotation=rotation,
                text="\n".join(text for _, text in lines),
                detected_page_number=detected_number,
                image_refs=image_refs,
            )
        )
        links.extend(_links(page, number))
    return NativeExtraction(blocks=tuple(blocks), pages=tuple(pages), links=tuple(links))
