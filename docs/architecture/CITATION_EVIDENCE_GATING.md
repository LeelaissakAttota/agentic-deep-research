# FV-11: Citation and Evidence Gating at Publication

**Status:** implemented on `fv-11-evidence-gating`  
**Task:** FV-11  
**Schema version:** `1.0`  
**DB schema change:** none. This feature is an in-memory gate over the report and the
research state; it does not add tables, columns or migrations.

## 1. Purpose

A research report is only publishable when every claim has an explicit
`claim -> evidence -> source -> research run` chain and every citation resolves
to real evidence from that same run. FV-11 adds a deterministic publication
gate that checks the whole chain before the report is handed to the
supervisor/persistence layer.

The gate is **additive**:

* it does not edit claims, citations or evidence;
* it does not delete valid content;
* it does not invent identifiers, excerpts, pages or provenance;
* it attaches `report["publication"]`, `report["publication_status"]` and
  `report["verified"]`; a verified report's content is left byte-for-byte
  unchanged. A report that is blocked or draft-labelled also gets a short
  `## Evidence Publication Gate` notice so the block cannot be missed.

Existing advisory modules (`P5-02` citation verification, `P5-04` claim-evidence
map, H5 verification) remain in place and keep their own statuses. FV-11 is the
publication gate; they are diagnostics that feed it.

## 2. Inputs and provenance authority

The gate reads:

| Input | Source in the system | Use |
|---|---|---|
| `state.gathered_evidence` | research state | authoritative evidence ids for the run |
| `state.consulted_sources` | research state | authoritative source ids for the run |
| `state.metadata["live_findings"]` | live research findings / demo fixtures | evidence rows, source rows, excerpts, locators |
| `report["claims"]` | analysis claims | claim ids, text, evidence ids |
| `report["citations"]` | numbered report citations | citation number, source id, excerpt, locators |
| `report["verification"]["claims"]` | H5 verifier output | verdict, method, `verified`, citations |

The same-run rule is: an evidence id or source id must be in
`gathered_evidence`/`consulted_sources`. `live_findings` are provenance for
those ids (excerpts, locators, extraction method), not membership: a finding
that lists an id the run never gathered is a broken chain and a hard failure.
Citation rows never create run membership; they only fill in provenance for ids
the run already knows.

`Evidence.source_id` is never treated as an evidence id, and a source id is never
promoted into an evidence id. Invalid strings are reported as
`invalid_evidence_id` rather than silently dropped or reinterpreted.

## 3. The relationship check

For every claim and every citation the gate verifies:

1. **Evidence exists** — the id is a UUID and is present in the run's evidence
   index (from `live_findings` evidence rows, or from a citation row only when
   the id is already known to the run).
2. **Source exists** — the evidence's `source_id` is present in this run's
   sources (from `consulted_sources` or `live_findings`).
3. **Same research run** — both ids are in the run sets above.
4. **Claim -> evidence -> source** — every evidence id on the claim resolves to
   exactly one source, and every citation number attached to the claim by H5
   points to a source in that claim's evidence chain. A citation to a different
   source is `source_mismatch`.
5. **Citation has evidence** — a citation with only a source id and no resolvable
   evidence id is `missing_evidence`; a source id is never accepted as evidence.
6. **Locators** — when `page`, `section` or `timestamp` is present it must be
   valid. A document-like source (`kind`/`source_type` in
   `attachment|document|pdf|file|report|paper|packet`, an attachment metadata
   flag, or a non-zero `page_count`) must have a page locator. Missing page on
   such a source is `missing_page`; a zero/negative page, empty section or
   non-ISO timestamp is an invalid locator.
7. **Availability** — a deleted, unavailable, unreachable or empty-text source
   is `source_unavailable`. It is never silently skipped; the report is blocked.
8. **Contradictions** — a claim with supporting and opposing evidence, or an H5
   `contradicted` verdict, is `CONFLICTING`. Any detected contradiction item
   also prevents `verified` publication.

Locator rules in detail:

* page: positive integer, positive numeric string, or a non-empty page label
  such as `iv` or `S12`; booleans, zero, negative numbers and empty strings are
  invalid;
* section: non-empty string; empty string or non-string is invalid;
* timestamp: ISO-8601 string (or `datetime`); empty or non-ISO is invalid;
* missing timestamp is allowed when the locator is not required (web sources
  commonly have no document timestamp); a present timestamp must parse.

## 4. Status model

The canonical statuses are the five required by FV-11:

| Status | Meaning | Produced from |
|---|---|---|
| `SUPPORTED` | claim has an LLM-verified supporting chain and no defect | H5 `supported` with an `llm:` method and `verified: true`, **all** evidence edges `supporting`, no opposing/partial/insufficient edge |
| `PARTIALLY_SUPPORTED` | support is partial | any `partially_supported`/`insufficient_evidence` edge, or H5 `partially_supported` |
| `UNSUPPORTED` | no usable support or a broken reference | H5 `unsupported`/`no_evidence`/`unverified`, missing evidence/source, cross-run reference, deleted source, locator defect, missing citation, H5 row that does not cite every source in the claim's evidence chain |
| `CONFLICTING` | evidence or verdict disagree | H5 `contradicted`, or supporting + opposing evidence on the same claim |
| `NEEDS_REVIEW` | not enough trustworthy verification to call it supported | no matching H5 row (even if the edge heuristic is partial), heuristic-only H5 verdict, `supported` verdict without `verified: true`, unknown verdict |

Only `NEEDS_REVIEW` is a new status name. Existing advisory modules keep their
own names:

* H5 `supported` + LLM method -> `SUPPORTED`; H5 `supported` + heuristic
  method -> `NEEDS_REVIEW` (H5 already refuses to call heuristic results
  verified; the gate makes that explicit in the publication status).
* H5 `partially_supported` -> `PARTIALLY_SUPPORTED`.
* H5 `unsupported`, `no_evidence`, `unverified` -> `UNSUPPORTED`.
* H5 `contradicted` -> `CONFLICTING`.
* `P5-04` `SUPPORTED`/`CONTRADICTED`/`MIXED`/`INSUFFICIENT_EVIDENCE` are
  advisory and are not overwritten; FV-11 adds the canonical publication
  statuses.

The status logic is independent per claim. A partial or insufficient evidence
edge forces `PARTIALLY_SUPPORTED` even when H5 says `supported`; a missing H5
row forces `NEEDS_REVIEW` even if the edge heuristic looks partial; an LLM
`supported` row without `verified: true` is `NEEDS_REVIEW`. H5 `supported` with
a heuristic method is also `NEEDS_REVIEW`. The edge heuristic can demote a
claim but can never promote one.

A heuristic verdict is never `SUPPORTED`, even when the lexical overlap is
high. This is intentionally stricter than the old advisory behavior and
preserves H5's fail-closed direction: `verified` can only become true when the
evidence is stronger, never weaker.

## 5. Publication policy

`build_publication_gate(report, state, mode="verified")` returns a pure object.
`apply_publication_gate(report, state, mode="verified")` attaches it. A verified
report keeps its content byte-for-byte unchanged; a blocked or draft-labelled
report also gets a visible notice so the block cannot be missed.

| Mode | Condition | `status` | `verified` | Content |
|---|---|---|---|---|
| `verified` (default) | every claim `SUPPORTED`, every citation `valid`, no errors/warnings that block, zero contradictions | `verified` | `true` | unchanged |
| `verified` | any unsupported/partial/conflicting/needs-review claim, invalid citation, validation error, or contradiction | `blocked` | `false` | notice appended |
| `draft` | any result, including a fully valid one | `draft` | `false` | notice appended |

`verified` requires all of:

* `counts.claims_supported == counts.claims_total` (and `claims_total > 0`);
* `counts.citations_invalid == 0`;
* `counts.errors == 0` after deduplication;
* `counts.contradictions == 0`.

There is no "soft" verified state and no fallback to advisory-only. A report
with a missing verification row, a heuristic-only verdict, or an unreferenced
broken citation is blocked; a non-demo report with an empty claim set is also
blocked. The one explicit exception is a synthetic/deterministic report
(`synthetic=True` or the DEMO banner) that carries no claim records: it is not a
real publication, so the gate is labelled `skipped` with `verified=true` and
leaves the content unchanged. A synthetic report that does carry claims is still
fully validated. Draft mode is available
through `DeterministicReportAgent(publication_mode="draft")` (and therefore
through `LlmReportAgent` via its kwargs); it is an explicit lower-assurance
mode, never a label for unverified content.

Offline/deterministic runs use H5 heuristic-only verdicts
(`method=heuristic`, `verified=false`). They can never reach `SUPPORTED`, so a
verified-mode report from that path is blocked, never verified. For an
explicitly labelled lower-assurance offline report, construct the agent with
`publication_mode="draft"`; the gate still validates every claim and citation
and lists the problems in `report["publication"]`. The gate never turns that
into `verified`.

If the gate itself raises unexpectedly, `DeterministicReportAgent` catches it,
records `publication_gate_error` with only the exception type, sets
`publication_status="blocked"` and `verified=false`, and appends a generic
blocked notice to the report content (no exception message, claim text or
credentials). It does not include the exception message, claim text or
credentials in the report.

## 6. Traceability per citation

Each entry in `publication.citations[]` contains:

| Field | Meaning |
|---|---|
| `number` | report citation number |
| `document` | source title, else URL, else `unavailable` |
| `source_id` | resolved source id |
| `evidence_id` | first resolved evidence id |
| `evidence_ids` | all evidence ids resolved for the citation |
| `page`, `section`, `timestamp` | locator carried by the evidence/source record |
| `extraction_method` | recorded extraction method, or `unknown` when absent |
| `research_run` | `state.id` |
| `url` | source URL when present |
| `status` | `valid` or `invalid` |
| `reasons` | human-readable issue list when invalid |

Each claim entry in `publication.claims[]` carries the same provenance on every
evidence edge, plus `relation` (`supporting`, `partially_supported`,
`opposing`, `insufficient_evidence`), a confidence from the deterministic
heuristic, a rationale, and any edge reasons. The heuristic is used only to
detect opposition/partial support and to annotate edges; it never upgrades a
claim to `SUPPORTED` by itself.

## 7. Validation codes

| Code | Meaning |
|---|---|
| `empty_report` | no content and no claim records |
| `no_claim_records` | content exists but `report["claims"]` is empty |
| `claim_without_evidence` | claim has no evidence ids |
| `invalid_evidence_id` | evidence id is not a UUID |
| `evidence_not_in_run` | evidence id is not in this research run |
| `evidence_record_missing` | evidence id has no source/excerpt provenance |
| `source_not_in_run` | source id is not in this research run |
| `source_record_missing` | source id has no provenance record |
| `source_unavailable` | deleted/unavailable source or no extractable text |
| `source_mismatch` | evidence or citation points to different sources in one chain |
| `evidence_not_cited` | an H5 row does not cite every source in the claim's evidence chain |
| `citation_without_source` | citation has no source and no resolvable evidence source |
| `source_ambiguous` | evidence ids come from multiple sources and there is no source id |
| `missing_evidence` | citation has no resolvable evidence id |
| `citation_missing` | H5 citation number has no report citation |
| `claim_without_citation` | H5 row has no citation numbers |
| `invalid_page` / `missing_page` / `invalid_section` / `invalid_timestamp` | locator defects |
| `verification_not_found` / `verification_missing` | no usable H5 verdict (warning -> `NEEDS_REVIEW`) |
| `heuristic_verdict` | heuristic-only supported verdict (warning -> `NEEDS_REVIEW`) |
| `unverified_verdict` | LLM `supported` verdict without `verified=true` (warning -> `NEEDS_REVIEW`) |

Source-level defects are deduplicated across the claim and citation checks, so
one unavailable source produces one gate error rather than two.

## 8. Examples

### Valid

Claim: `Lithium battery recycling recovers valuable cathode materials efficiently.`
Evidence E1 from source S1, excerpt with the same fact, H5 `supported` / `llm:test`.
Result: `verified`, claim `SUPPORTED`, citation `valid`, with document, ids,
page/section/timestamp, extraction method and research run in traceability.

### Missing citation

Claim cites evidence E1, but the H5 row lists citation `[99]` and the report has
only `[1]`. Result: `blocked`, claim `UNSUPPORTED`, error `citation_missing`.

### Missing verification

A claim has a partial evidence excerpt but no H5 row at all. Result: `blocked`,
claim `NEEDS_REVIEW`, warning `verification_not_found`. The edge heuristic may
describe the excerpt as partial; it cannot promote the claim to
`PARTIALLY_SUPPORTED` without an H5 verdict.

### H5 supported but one evidence edge is partial

The claim cites two excerpts: one supporting, one partial. H5 returns
`supported`/`llm:`/`verified=true`. Result: `blocked`, claim
`PARTIALLY_SUPPORTED`. A supported verdict cannot outvote a partial edge; the
gate requires every evidence edge to be supporting for `SUPPORTED`.

### Cross-run evidence

Claim cites an evidence id that is not in `gathered_evidence`
(`live_findings` are provenance only). Result: `blocked`,
`evidence_not_in_run`, `UNSUPPORTED`. The gate does not try to find the id in
another run or infer its source.

### Wrong source

Evidence comes from S1, but the H5 citation points to S2 (both in the run).
Result: `blocked`, `source_mismatch`, `UNSUPPORTED`.

### Deleted source

The live source row has `available: false`, `status: deleted`, or an empty
excerpt. Result: `blocked`, `source_unavailable`, `UNSUPPORTED`; the source is
reported explicitly, not skipped.

### Partial evidence

One supporting excerpt and one partial excerpt, H5 `partially_supported`.
Result: `blocked`, claim `PARTIALLY_SUPPORTED`; publication is not verified.

### Conflicting evidence

One supporting and one opposing excerpt for the same claim. Result: `blocked`,
claim `CONFLICTING`, and `counts.contradictions` is incremented when the
advisory contradiction builder also records the pair.

### Missing/invalid locator

A document-like source has `page: null` (`missing_page`), `page: 0`
(`invalid_page`), an empty section (`invalid_section`) or a non-ISO timestamp
(`invalid_timestamp`). Result: `blocked`, `UNSUPPORTED`.

### Empty report

`content` empty and no claims: `blocked`, `empty_report`. Content with no claim
records: `blocked`, `no_claim_records`. Neither is silently published.

## 9. Determinism and purity

* `build_publication_gate` is pure: it does not mutate the report or state.
* The same inputs produce the same object. Citations are processed in ascending
  number order; claims keep report order; issues are deterministic and sorted by
  the underlying collection order (no set iteration in output).
* No wall-clock value is written into the gate object. The only timestamps are
  the source locators supplied by the run.
* `apply_publication_gate` is intentionally mutating because the report builder
  already treats report dicts as mutable assembly objects; it is idempotent in
  its gate fields (it replaces `publication`, `publication_status`, `verified`
  and appends one gate section per call, so call it once per report).

## 10. Relationship to existing work

* **H5** (`claim_verification_policy.py`) remains the per-claim fail-closed
  judge policy. FV-11 consumes its rows and adds the publication gate; it does
  not weaken H5. A heuristic H5 result can never become `SUPPORTED`.
* **P5-02** (`citation_verification.py`) remains advisory and non-blocking.
  FV-11 is stricter and blocking; P5-02 output is not replaced.
* **P5-04** (`claim_evidence_map.py`) remains advisory and additive. FV-11
  reuses the same real ids and adds the source/run and publication checks.
* **P5-03** contradiction detection feeds `counts.contradictions`; any
  recorded conflict blocks `verified`.
* **Source dedup** (`source_dedup.py`) is untouched.

## 11. Tests

`tests/unit/test_fv11_publication_gate.py` covers 37 test cases (30 test
functions; the locator test is parametrized into three), including: valid
supported claim and traceability; missing citation; invalid/cross-run evidence;
cross-run source; wrong source; citation without evidence; invalid citation
evidence id; missing/invalid page, section and timestamp; conflicting evidence;
deleted source; partial evidence; empty report; empty synthetic report; content
without claim records; missing verification (including a partial edge without
an H5 row); heuristic-only verdict; supported verdict without `verified=true`;
H5 row missing a claim evidence source; evidence present in findings but not in
the run; supported verdict with a partial edge; all five status mappings;
unreferenced invalid citation; draft mode; determinism; input purity; and a
publication-time gate failure that must stay blocked, show a notice and not
leak the exception message.

No database is required for these tests. The full suite runs once under the
project's test-DB lock rules.

## 12. Operations

Default publication is `verified` mode. Operators who need an explicitly
labelled lower-assurance report can construct the agent with
`publication_mode="draft"`; the report is still gated and is never marked
`verified`. Offline/deterministic runs are heuristic-only, so they are blocked
in verified mode by design; use draft for an explicitly labelled offline
report. There is no configuration that turns the gate off in verified mode.
Note: offline/demo reports without verified citations are intentionally BLOCKED by the FV-11 fail-closed publication gate; this is by design, not a defect.
A deployment that needs to persist `Evidence`/`Source` rows separately would
need a future migration; FV-11 deliberately does not add one.