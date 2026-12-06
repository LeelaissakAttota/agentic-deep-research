# Real-world labelled retrieval evaluation (BEIR SciFact subset)

This suite measures the same four retrieval modes on **public documents with human relevance
judgements**. It is additive: the original synthetic suite (`RETRIEVAL_EVAL.md` and
`docs/benchmarks/results/retrieval.json`) is deliberately left untouched.

```bash
uv run --no-sync -- python scripts/bench_retrieval_real.py
# deterministic rebuild of the committed subset from the ignored local cache:
uv run --no-sync -- python scripts/bench_retrieval_real.py --build-subset
```

The committed result file is `docs/benchmarks/results/retrieval_real.json`
(`suite: "retrieval-real"`, shared benchmark schema).

## Step 0 finding: the offline vector path is a hash embedder, not a semantic model

Inspection of `scripts/eval_retrieval.py`, `scripts/bench_retrieval.py`,
`src/deep_research/memory/embeddings.py` and `src/deep_research/rag/{hybrid,index,service,kg}.py`
showed:

- `bm25` = `bm25_scores` + `rank_by` (Okapi BM25, k1=1.5, b=0.75).
- `vector` = exact dot-product search over **HashingEmbedder(256)** vectors: blake2b feature
  hashing of unigrams + bigrams in `LocalIndex`. There is no pgvector, FAISS or numpy in the
  `test` extra. **Yes — offline vector retrieval only has a hash ("fake") embedder.**
  `SentenceTransformerEmbedder` (`all-MiniLM-L6-v2`) exists in source but requires the
  optional `memory`/`rag` extra and a model download, which this task does not permit.
- `hybrid` = `RagService` reciprocal-rank fusion (RRF k=60) of BM25 and the vector ranking.
- `graphrag` = the same fusion with `rag/kg.py`'s dependency-free entity-graph ranking as a
  third ranking; reported as `skipped: reason` if the graph path cannot be built.
- Quality metric functions are imported from `scripts/eval_retrieval.py` (not reimplemented),
  so numbers are directly comparable in definition with the historical synthetic baseline.

Consequence: the `vector`, `hybrid` and `graphrag` rows below measure lexical hashing, **not**
semantic retrieval. They should be read as a lower bound for what a real embedder would do.

## Dataset, source and license

- **Dataset:** BEIR adaptation of **SciFact** (scientific claim verification), selected because
  it is public, free, needs no login, and ships human relevance judgements in `qrels/test.tsv`.
- **Official source:** `https://public.ukp.informatik.tu-darmstadt.de/thakur/BEIR/datasets/scifact.zip`
  (one download, 2,816,079 bytes, SHA256
  `536e14446a0ba56ed1398ab1055f39fe852686ecad24a6306c80c490fa8e0165`).
  Original archive: 5,183 documents, 1,109 queries, 339 test qrels.
- **License source (owner-verified):**
  `https://github.com/allenai/scifact/blob/master/LICENSE.md`.
- **Exact licenses:**
  - SciFact **claims and evidence/relevance annotations** (queries and qrels): **CC BY 4.0**.
  - **Abstracts** (`corpus.jsonl`, from S2ORC): **ODC-By 1.0**.
  - **SciFact code:** **Apache 2.0**.
  - **BEIR packaging code:** **Apache 2.0**.
- **EVIDENCE:** the official SciFact `LICENSE.md` cited above was verified by the owner; the
  archived BEIR distribution zip itself contains only `corpus.jsonl`, `queries.jsonl`,
  `qrels/test.tsv` and `qrels/train.tsv` (no bundled LICENSE file), so the source URL above is
  the authoritative record. No further download was made for this correction.
- **Attribution:** Wadden et al., "Fact or Fiction: Verifying Scientific Claims" (EMNLP 2020),
  arXiv:2004.14974. The committed v1 subset is a **modified derivative** of SciFact (sampled
  deterministically with seed `20261206`), credited to SciFact/AllenAI and BEIR; it is not the
  original release.
- **Metadata handling:** BEIR SciFact supplies `_id` (a PubMed ID), `title`, `text` and empty
  `metadata`. `url` is deterministically derived as
  `https://pubmed.ncbi.nlm.nih.gov/<pmid>/`; `doi` is `null` because BEIR provides no DOI
  (**no DOI was invented**); `doc_type` is `scientific_abstract`; `publication` carries the
  PMID and source, with `year: null` where unavailable. Each record carries `provenance`,
  `license`, `license_source` and `attribution` (abstracts: ODC-By 1.0; queries and qrels:
  CC BY 4.0); `ids.json` and `agent_proposed.json` additionally carry a `_provenance` block
  with all four licenses. `checksums.sha256` is in `tests/fixtures/real_retrieval/v1/`.
- The unmodified archive lives only in the ignored local cache
  `tests/fixtures/real_retrieval/raw_cache/` (one `.gitignore` line). The ~0.5 MB versioned
  subset under `tests/fixtures/real_retrieval/v1/` is committed.

## Deterministic sampling

1. Take the sorted set of the 300 query IDs with BEIR test qrels.
2. `random.Random(20261206).sample(...)` selects **60** queries; sort the selection.
3. Keep **every** document judged for those queries, then pad to **200** documents with
   randomly sampled unjudged documents from the corpus (same seeded RNG).
4. Copy each qrel row verbatim from `qrels/test.tsv`; no label is created or promoted.

Result: 200 documents / 60 queries / 64 human qrels. `ids.json` records the query IDs and
judged document IDs; `checksums.sha256` pins the original archive and every committed file.

## Relevance labels: human only

- SciFact's BEIR test qrels are **binary human judgements**: score `1` = relevant, absence =
  unjudged. Mapping into the evaluator's 0–3 grade scale is **identity** (`1 -> 1`, unjudged
  treated as `0` for closed evaluation); grades 2 and 3 are unused because the source has no
  finer scale. Original grade is preserved as `original_grade` alongside `grade`.
- Each qrel stores `label_source: "human"`. `agent_proposed.json` is an empty map: **no
  agent-proposed labels were added**. Any future label must be `label_source:
  "agent-proposed"`, carry `needs_human_review: true`, and is excluded from scoring by
  `load_fixture()`.
- Absence of a qrel is an unjudged document, not a human "not relevant" verdict. Metrics use
  the standard closed-world assumption; this creates known pool bias (see Limitations).

## Metrics (same corpus and queries for every mode)

`P@5`, `P@10`, `R@5`, `R@10`, `MRR@10`, `nDCG@10` use the existing evaluator's definitions
(grade >= 1 = relevant; exponential gains `2**grade - 1`; grade-aware ideal ranking).
`evidence_coverage@10` = fraction of queries whose top 10 contains at least one human-judged
relevant document. `latency_p50_ms` / `latency_p95_ms` are linear-interpolated per-query
wall-clock percentiles — **observations, never a gate**. Quality values are macro-averaged
over the 60 queries and rounded to four decimals; two runs of `evaluate()` are byte-identical
when latency measurement is off.

## Measured results (run 2026-12-06, Windows 11, Python 3.12.10, git 7f273f1)

| Mode | P@5 | P@10 | R@5 | R@10 | MRR@10 | nDCG@10 | EvCov@10 | p50 ms | p95 ms |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| bm25 | 0.1967 | 0.1000 | 0.9167 | 0.9333 | 0.8296 | 0.8539 | 0.9333 | 4.5272 | 12.0979 |
| vector (hashing-256) | 0.0900 | 0.0567 | 0.4083 | 0.5250 | 0.3437 | 0.3826 | 0.5500 | 10.2040 | 19.6984 |
| hybrid (RRF) | 0.1800 | 0.0933 | 0.8333 | 0.8667 | 0.6437 | 0.6946 | 0.8667 | 93.0473 | 207.4303 |
| graphrag | 0.1733 | 0.0933 | 0.8000 | 0.8667 | 0.6431 | 0.6950 | 0.8667 | 123.7636 | 276.6468 |

All four modes produced measurements (GraphRAG was **not** skipped). Latency is
machine-specific and includes the in-memory RRF/entity-graph work; it is not end-to-end
latency and is not comparable across machines.

## Comparison with the historical synthetic baseline (kept, not replaced)

Historical numbers are from `docs/benchmarks/results/retrieval.json` (`git_sha 2ae6cbd`) and
`docs/benchmarks/RETRIEVAL_EVAL.md`; that file and suite were not modified.

| Mode | Synthetic R@10 | Real R@10 | Synthetic nDCG@10 | Real nDCG@10 | Synthetic MRR@10 | Real MRR@10 |
|---|---:|---:|---:|---:|---:|---:|
| bm25 | 0.7889 | 0.9333 | 0.8898 | 0.8539 | 0.9333 | 0.8296 |
| vector | 0.7222 | 0.5250 | 0.7079 | 0.3826 | 0.7067 | 0.3437 |
| hybrid | 0.8444 | 0.8667 | 0.8633 | 0.6946 | 0.8667 | 0.6437 |
| graphrag | 0.8444 | 0.8667 | 0.8633 | 0.6950 | 0.8667 | 0.6431 |

These are **not** like-for-like quality comparisons: the synthetic corpus has 30 short
hand-written documents with 15 hand-assigned graded queries, while this subset has 200 long
scientific abstracts with 60 binary human-judged queries. P@k is much lower here because each
query has ~1 relevant document among 200 (vs ~2 among 30). The useful signal is directional:
lexical BM25 is strong on this hash-embedding-only offline path, GraphRAG again gives no
measurable gain over hybrid, and the real human judgements expose the hash embedder's weak
 Recall@10 (0.5250) far more clearly than the synthetic fixture did (0.7222).

## Limitations

- Binary, sparse qrels (64 rows / 60 queries) and 136 unjudged distractors: closed-world
  evaluation understates precision and may reward any system that surfaces the pooled
  documents (pool bias). Grades 2–3 are simply absent from the source.
- 60 of the 300 available judged queries and 200 of 5,183 documents: a deterministic small
  subset, not a full BEIR leaderboard run.
- Long abstracts favour lexical term matching; short synthetic documents did the same for a
  different reason. Neither result claims lexical retrieval beats hybrid in production.
- `HashingEmbedder` is not semantic; a proper `all-MiniLM-L6-v2` run would need an allowed
  model download and a dependency extra, both out of scope here.
- `ms/query` here is a local in-memory observation, not SLA evidence. No answering, citation
  gating or reranking is measured.
- License provenance is verified from the official SciFact `LICENSE.md` (URL above); the
  committed subset is a modified derivative, not the original release.
