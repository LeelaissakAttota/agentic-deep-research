# OCR Accuracy Benchmark

Measured CER (Character Error Rate) and WER (Word Error Rate) for the **FV-18 OCR** task using synthetic fixtures generated under `tests/fixtures/ocr/` with Pillow. Engine: `rapidocr-onnxruntime>=1.2` (optional extra `ocr`). Results are **SYNTHETIC** — no real scanned documents, no handwriting, English only.

The optional `ocr` extra (rapidocr-onnxruntime plus the pytesseract fallback) already existed on `origin/main`. This PR adds **no dependency changes** (`pyproject.toml` and `uv.lock` are byte-identical to main) and contributes only this benchmark, its fixtures and documentation.

## Method

1. Generate 12 fixture PNGs (`image_01.png` ... `image_12.png`) with `scripts/generate_ocr_fixtures.py` (`random.seed(7)`), 800x600, text drawn at (200, 200) with default font size 24.
2. Each image carries its ground-truth text in `tests/fixtures/ocr/ground_truth.json`.
3. Run `uv run --no-sync python scripts/bench_ocr_accuracy.py --fixtures-dir tests/fixtures/ocr --out docs/benchmarks/results/ocr_accuracy.json` in this worktree's own `.venv`.
4. Metric functions in `scripts/bench_ocr_accuracy.py`:
   - `_normalize_ws(text)` — collapse whitespace to single spaces.
   - `cer(extracted, expected)` — Levenshtein distance / length of expected (whitespace-normalized) characters.
   - `wer(extracted, expected)` — token edit distance / number of reference tokens.
5. Raw engine output is used as the hypothesis; CER/WER are not post-processed. Runtime is wall-clock per page around the OCR call.

## Fixtures (synthetic)

| File | Generator behavior |
|---|---|
| image_01.png | clean printed |
| image_02.png | clean printed |
| image_03.png | GaussianBlur(3) applied to blank canvas before text is drawn |
| image_04.png | rotate(-3, expand=True) applied to blank canvas before text is drawn |
| image_05.png | contrast 0.5 applied to blank canvas before text is drawn |
| image_06.png | clean printed + horizontal gray line (table-like) |
| image_07.png | clean printed |
| image_08.png | clean printed |
| image_09.png | clean printed |
| image_10.png | clean printed |
| image_11.png | grayscale canvas (`L`) before text is drawn |
| image_12.png | clean printed (repeat of image_08 text) |

Note: for image_03/04/05 the transform is applied to the blank canvas *before* `ImageDraw.text`, so the drawn text itself is not degraded. This is documented rather than silently claimed as a degraded-text fixture.

## Per-page Results (re-measured 2026-12-08)

| Fixture | CER | WER (raw, primary) | Runtime (ms) |
|---|---:|---:|---:|
| image_01.png | 0.1458 | 1.0000 | 1800.17 |
| image_02.png | 0.1207 | 0.1250 | 1175.52 |
| image_03.png | 0.1429 | 1.0000 | 1171.51 |
| image_04.png | 0.0204 | 0.2500 | 1230.90 |
| image_05.png | 0.1400 | 1.0000 | 1177.41 |
| image_06.png | 0.1458 | 1.0000 | 1562.25 |
| image_07.png | 0.0577 | 0.6250 | 1371.93 |
| image_08.png | 0.1346 | 1.0000 | 1468.72 |
| image_09.png | 0.1304 | 1.0000 | 1476.79 |
| image_10.png | 0.1458 | 1.0000 | 1485.92 |
| image_11.png | 0.0577 | 0.6250 | 2064.60 |
| image_12.png | 0.1346 | 1.0000 | 1348.97 |

## Aggregate Results

| Metric | Mean | Median |
|---|---:|---:|
| CER (char error rate) | 0.1147 | 0.1346 |
| WER (word error rate, raw, primary) | 0.8021 | 1.0000 |

Per-page detail is kept here as a Markdown table; the JSON result file contains only the dashboard schema (`suite`, `generated_at`, `git_sha`, `env`, `results`).

Full JSON: `docs/benchmarks/results/ocr_accuracy.json`

## WER Root Cause

Observed by dumping raw `RapidOCR()` output on the pages whose raw WER >= 0.9 (ground truth | raw boxes | our joined hypothesis):

| Page | Ground truth | Raw boxes | Our joined hypothesis |
|---|---|---|---|
| image_01.png | Kilo echo mike uniform bravo charlie romeo delta | 1 box: `Kiloechomikeuniformbravocharlieromeodelta` | `Kiloechomikeuniformbravocharlieromeodelta` |
| image_03.png | Mike bravo hotel bravo romeo echo juliet november | 1 box: `Mikebravohotelbravoromeoechojulietnovember` | `Mikebravohotelbravoromeoechojulietnovember` |
| image_05.png | Romeo november yankee kilo oscar sierra oscar lima | 1 box: `Romeonovemberyankeekilooscarsierraoscarlima` | `Romeonovemberyankeekilooscarsierraoscarlima` |

Each page has a **single** box, and that box itself contains the words concatenated without spaces. Joining boxes with spaces cannot restore word boundaries, so this is engine behavior rather than a bug in our join code. Decision: **keep raw WER as the primary WER**; no secondary WER metric is reported. CER (~0.11–0.14) still reflects the character-level errors, including missing spaces.

## Limitations

1. Synthetic fixtures — not real scanned documents, no handwriting, English only.
2. RapidOCR uses ONNX models bundled with the pip package; no paid/live calls.
3. Engine imports are lazy inside `ocr_image_bytes`, so CER/WER unit tests run without the `ocr` extra; the benchmark itself needs it.
4. Real-document OCR benchmark deferred per owner decision.
5. Results reflect engine output quality on these fixtures; rapidocr may misrecognize garbled text.
6. Transform styles on image_03/04/05 are applied before text is drawn (see Fixtures table), so they do not degrade the text.

## Link to full JSON

`docs/benchmarks/results/ocr_accuracy.json`
