# FV-08 — Document ingestion architecture

**Status:** Implemented and unit-tested. Evaluation numbers are in
[`docs/benchmarks/PDF_OCR_EVALUATION.md`](../benchmarks/PDF_OCR_EVALUATION.md).
**Dependencies:** implemented with libraries **already installed** in the project
(`pypdf`, `Pillow`). No dependency, lockfile, schema or migration change was made.
**Scope:** PDF text/scan/figure/table ingestion and retrieval chunking. Audio/video
(FV-09) and verification (FV-11) are out of scope.

## 1. Pipeline

```
bytes ──► classify.inspect_pdf ──► extract.extract_native ──► figures + tables
              │                          │                         │
              │                          └──────────┬──────────────┘
              ▼                                     ▼
        corrupt / encrypted                ocr_adapter.ocr_blocks (only image-only pages)
              │                                     │
              └──────────────► pipeline.ingest_pdf ◄┘
                                     │
                                     ▼
                        NormalizedDocument (models.py)
                                     │
                                     ▼
                    chunks.to_doc_chunks / to_rag_chunks
                                     │
                                     ▼
                 retrieval (attachment_context / evidence)
```

Module map (`src/deep_research/document_ingest/`):

| Module | Responsibility |
|---|---|
| `models.py` | Normalized document model: `NormalizedDocument`, `Block`, `Page`, `Figure`, `Table`, `Link`, status constants. |
| `classify.py` | `inspect_pdf(bytes) -> Inspection`; classifies `native_text`, `scanned`, `mixed`, `encrypted_unsupported`, `corrupt`. Never raises on hostile input. |
| `extract.py` | Native extraction: ordered lines, reading order (two-column + 90°/270° rotation), headings/sections, page numbers, equations, link annotations, bboxes. |
| `ocr_adapter.py` | Pluggable page-level OCR protocol, `UnavailableOcrAdapter`, `FreeOcrAdapter` (wraps the existing local OCR helper), `pages_needing_ocr`, `ocr_blocks`. |
| `figures.py` | Embedded raster extraction with page + bbox + content-addressed ref, caption association, `ImageUnderstandingAdapter` protocol and the `NullImageUnderstandingAdapter` default. |
| `tables.py` | Pipe/whitespace table detection, structure + cells, caption association, cross-page continuation merge. |
| `pipeline.py` | `ingest_pdf` / `ingest_many` orchestration, warnings, provenance-preserving `NormalizedDocument`. |
| `chunks.py` | One retrieval chunk per text/table/caption/figure block, keeping `doc_id` + `page`; maps to the existing RAG `Chunk` and attachment→evidence selector. |

## 2. Classification

`inspect_pdf` checks the `%PDF-` header, opens the file with `pypdf` in
non-strict mode, and decides per page whether the native text layer is usable
(≥ 20 non-whitespace characters):

* `native_text` — every page has a usable text layer.
* `scanned` — no page has a usable text layer (image-only).
* `mixed` — some pages have text, some do not (e.g. a text page plus a scanned page).
* `encrypted_unsupported` — encrypted PDFs are not decrypted; the document is
  returned with a reason and no content.
* `corrupt` — missing header, no pages, or an unreadable structure.

Classification never throws for malformed bytes; it returns a reason string that
is surfaced in `NormalizedDocument.warnings`.

## 3. Native extraction

* Text is collected with `pypdf`'s visitor callback to obtain per-fragment
  coordinates; a plain-text fallback assigns synthetic coordinates if the visitor
  yields nothing.
* Lines are grouped by baseline, ordered top-to-bottom, and split into two
  columns when there is a wide (>120 pt) well-populated x-gap. Pages rotated
  90°/270° are ordered by the rotated axis.
* All-caps/numbered short lines are treated as headings and start a new
  `section`; lines containing equation markers are tagged `equation`.
* Page numbers are detected and recorded on `Page.detected_page_number`.
* Link annotations are read into `Link(page, uri, rect)` where present.
* Every block carries `bbox` and provenance `{source: pypdf_native, page}`.

## 4. OCR adapter

The OCR interface is optional and pluggable:

```python
class OcrAdapter(Protocol):
    name: str
    version: str | None

    def available(self) -> bool: ...
    def ocr_image(self, data: bytes, page: int) -> OcrPageResult | None: ...
```

`OcrPageResult` carries per-line text, bbox (when the engine provides it),
confidence, engine name/version and a `coords_available` flag. Only pages whose
native text layer is missing/short are OCR'd.

**No OCR engine is installed in this environment** (`rapidocr_onnxruntime`,
`pytesseract` and the `tesseract` binary are absent), so the default resolves to
`UnavailableOcrAdapter` and the document reports `ocr_status = "ocr_unavailable"`
with an explanatory warning. It **never** returns silently empty text for a
scanned page: the page also receives an explicit figure-reference block.

Selection: `IngestOptions.ocr_adapter` (programmatic) or the optional
`ADR_PDF_OCR_ENGINE` environment key (`auto`/`free_local` to use an installed
engine, `off` to disable).

## 5. Figures and image understanding

`embedded_images` inventories raster images via `pypdf`, with page number,
content-addressed reference (`sha256` prefix), format and dimensions. Placement
matrices in the page content stream are parsed to recover a bbox when possible.

Caption association uses `associate_caption`: a labelled caption (`Figure N`,
`Fig N`) or the nearest text immediately below the image within 160 pt. The
method (`nearest_below`/`none`) and a confidence score are recorded.

Semantic understanding goes through `ImageUnderstandingAdapter`. The default
`NullImageUnderstandingAdapter` has `semantic = False` and returns `None`; the
figure records `understanding_status = "null_adapter"`. It never fabricates a
description. A future multimodal adapter can be injected without changing the
pipeline.

## 6. Tables

`extract_tables` recognises pipe-delimited rows and whitespace-aligned rows,
builds cell structure, associates a preceding `Table N` caption, and merges a
continuation across a page boundary when the caption labels match (page span
recorded). Extracted **cells/values** are kept separate from
`Table.interpretation`, which is `None` unless a caller supplies an interpreter.

## 7. Normalized blocks

Each `Block` carries: `doc_id`, `page`, `ord`, `section`, `text`,
`extraction_method` (`native_text`/`ocr`/`table`/`caption`/`figure_ref`/
`equation`), `confidence`, optional `figure_ref`/`table_ref`, `bbox`, and a
`provenance` dict. `NormalizedDocument` aggregates pages, blocks, figures, tables,
links and per-document status (OCR, image understanding, warnings).

## 8. Retrieval integration

`to_doc_chunks` emits one chunk per non-empty block and preserves `doc_id`,
`page`, `section`, `extraction_method`, `confidence`, `figure_ref`, `table_ref`,
`bbox` and `provenance`.

* `as_rag_chunk` maps to the existing `deep_research.rag.chunking.Chunk`, storing
  `doc_id` in `doc_hash`, `doc_id#p<page>` in `source_id`, and `p<page> <section>`
  in `section`.
* `to_attachment_entries` feeds the existing attachment→evidence pipeline.
* `retrieve_document_sources` proves that selected `Source`/`Evidence` objects
  keep a page reference end to end.

## 9. Limits and known gaps

* Extraction uses `pypdf` only; there is no `pdfplumber`/PyMuPDF layout engine, so
  complex tables and figures beyond the heuristics above may be missed.
* OCR is a working interface but has **no installed engine** here; accuracy is
  unmeasured (CER/WER skipped, see the evaluation doc).
* Image captions are heuristic (labelled/nearest-below), not guaranteed.
* `ingest_pdf` does not enforce `IngestOptions.max_pages` on extraction yet; the
  large-PDF fixture is 60 pages, below the 200-page constant.
* No persistence/migration is added; ingestion produces in-memory normalized
  documents and retrieval chunks. Storing them is a separate integration task.

## 10. Tests

`tests/unit/test_fv08_*.py` cover classification (native/scanned/mixed/encrypted/
corrupt), ordering and rotation, low-resolution scans, multi-column reading order,
tables across pages, embedded figures, equation text, empty pages, corrupt PDFs,
large PDFs, duplicate documents, the OCR-unavailable path, the Null understanding
adapter, provenance-preserving chunks, and benchmark schema/honest skips.
