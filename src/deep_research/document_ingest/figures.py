"""Embedded-image extraction, caption association and a Null understanding adapter."""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass
from typing import Any, Protocol

from PIL import Image

from deep_research.document_ingest.extract import page_lines
from deep_research.document_ingest.models import Bbox, Figure, NULL_UNDERSTANDING

MAX_IMAGES = 50
MAX_IMAGE_BYTES = 8 * 1024 * 1024
_CAPTION = re.compile(r"^(?:Figure|Fig\.?|FIGURE)\s*\d+", re.I)
_PLACEMENT = re.compile(r"(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+(-?[\d.]+)\s+cm\s*/([A-Za-z0-9_.-]+)\s+Do")


@dataclass(frozen=True)
class EmbeddedImage:
    page: int
    name: str
    data: bytes
    image_format: str
    width: int
    height: int
    bbox: Bbox | None
    image_ref: str


def _placements(page: Any) -> dict[str, Bbox]:
    try:
        contents = page.get_contents()
        raw = b"" if contents is None else contents.get_data()
        stream = raw.decode("latin-1")
    except Exception:
        return {}
    out: dict[str, Bbox] = {}
    for match in _PLACEMENT.finditer(stream):
        a, d, e, f = (float(match.group(i)) for i in (1, 4, 5, 6))
        name = match.group(7)
        out[name] = (e, f, e + abs(a), f + abs(d))
    return out


def embedded_images(reader: Any, limit: int = MAX_IMAGES) -> tuple[EmbeddedImage, ...]:
    """Find embedded raster images with page, bounding box and a content-addressed ref."""

    found: list[EmbeddedImage] = []
    for number, page in enumerate(reader.pages, 1):
        if len(found) >= limit:
            break
        placements = _placements(page)
        try:
            images = list(page.images)
        except Exception:
            images = []
        for image in images:
            if len(found) >= limit:
                break
            try:
                data = bytes(getattr(image, "data", b"") or b"")
            except Exception:
                continue
            if not data or len(data) > MAX_IMAGE_BYTES:
                continue
            name = str(getattr(image, "name", "image"))
            width = height = 0
            fmt = "unknown"
            try:
                with Image.open(io.BytesIO(data)) as pil:
                    width, height = int(pil.width), int(pil.height)
                    fmt = (pil.format or "unknown").upper()
            except Exception:
                pass
            key = name.split()[-1].split(".")[0] if name else name
            found.append(
                EmbeddedImage(
                    page=number,
                    name=name,
                    data=data,
                    image_format=fmt,
                    width=width,
                    height=height,
                    bbox=placements.get(key) or placements.get(name),
                    image_ref=hashlib.sha256(data).hexdigest()[:16],
                )
            )
    return tuple(found)


def associate_caption(
    lines: list[tuple[Bbox, str]], page: int, bbox: Bbox | None, kind: str = "Figure"
) -> tuple[str | None, int | None, float, str]:
    """Nearest labelled caption below an object; returns (caption, page, confidence, method)."""

    if not lines:
        return None, None, 0.0, "none"
    label = re.compile(rf"^({kind}|{kind[:3]}\.?)\s*\d+", re.I)
    y_bottom = bbox[1] if bbox else -1.0
    candidates: list[tuple[float, float, tuple[Bbox, str]]] = []
    for entry in lines:
        text = entry[1].strip()
        y = entry[0][1]
        labelled = bool(label.match(text))
        distance = max(0.0, y_bottom - y) if bbox else 0.0
        if labelled or (bbox and 0.0 <= distance <= 160.0):
            score = (0.0 if labelled else 1.0, distance)
            candidates.append((score[0], score[1], entry))
    if not candidates:
        return None, None, 0.0, "none"
    candidates.sort(key=lambda item: (item[0], item[1]))
    distance, entry = candidates[0][1], candidates[0][2]
    labelled = bool(label.match(entry[1].strip()))
    confidence = round(1.0 if labelled and distance <= 40.0 else max(0.3, 1.0 - distance / 200.0), 3)
    return entry[1].strip()[:500], page, confidence, "nearest_below"


class ImageUnderstandingAdapter(Protocol):
    """Optional semantic adapter. The default implementation must never claim understanding."""

    name: str
    semantic: bool

    def describe(self, data: bytes, page: int, bbox: Bbox | None) -> str | None: ...


class NullImageUnderstandingAdapter:
    """Default: no model, no network, no semantic claim."""

    name = "null"
    semantic = False

    def describe(self, data: bytes, page: int, bbox: Bbox | None) -> str | None:
        return None


def build_figures(
    doc_id: str, reader: Any, images: tuple[EmbeddedImage, ...], adapter: ImageUnderstandingAdapter | None = None
) -> tuple[Figure, ...]:
    understander = adapter or NullImageUnderstandingAdapter()
    figures: list[Figure] = []
    for index, image in enumerate(images, 1):
        lines = page_lines(reader.pages[image.page - 1])
        caption, caption_page, confidence, method = associate_caption(lines, image.page, image.bbox)
        description = understander.describe(image.data, image.page, image.bbox) if understander.semantic else None
        figures.append(
            Figure(
                doc_id=doc_id,
                page=image.page,
                figure_id=f"{doc_id}:fig{index}",
                image_ref=image.image_ref,
                image_format=image.image_format,
                width=image.width,
                height=image.height,
                bbox=image.bbox,
                caption=caption,
                caption_page=caption_page,
                caption_confidence=confidence,
                association_method=method,
                understanding=description,
                understanding_status=NULL_UNDERSTANDING if description is None else "described",
                understanding_adapter=understander.name,
            )
        )
    return tuple(figures)
