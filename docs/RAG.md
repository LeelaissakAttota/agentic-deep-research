# Retrieval-Augmented Generation (M11)

RAG is **off by default**. It adds grounded passages to a report as an additive
field (`retrieved_context`); it never changes a claim's verification verdict.
Claims backed only by retrieved passages are still processed by the H5 claim
verifier and stay `unverified` when evidence is missing or a check fails.

## Configuration (no secrets in this file)

| Variable | Default | Meaning |
|---|---|---|
| `ADR_RAG_ENABLED` | `false` | Enables RAG. Off means no retrieval and no embedding calls. |
| `ADR_RAG_TOP_K` | `6` | Number of passages returned per query. |
| `ADR_RAG_CHUNK_WORDS` | `120` | Chunk size in words (the repo's "chunk size" setting). |
| `ADR_RAG_OVERLAP_WORDS` | `30` | Trailing words carried into the next chunk. |
| `ADR_RAG_MIN_SIMILARITY` | `0.35` | Cosine gate used by the answer-support check. |
| `ADR_RAG_INDEX` | `auto` | `auto`/`pgvector` uses the Alembic-backed pgvector table when available; `local` forces the local index. |
| `ADR_RAG_INDEX_DIR` | `data/rag` | Local fallback index directory. |
| `ADR_RAG_EMBEDDINGS` | `local` | `local` (sentence-transformers) or `api`. |
| `ADR_RAG_API_BASE` / `ADR_RAG_API_MODEL` | OpenRouter free endpoint/model | Used only when `embeddings=api`; only `:free` models or a localhost server are accepted. |
| `ADR_RAG_API_KEY` | unset | Optional. When unset, the app may use `DEEP_RESEARCH_OPENROUTER_API_KEY` from the operator's private `.env`. **Never pass a key on the command line or commit one.** |

The real provider is never used by tests. Tests use a deterministic fake
embedder; the H5 verifier remains the only component that decides whether a
claim is verified.

## PostgreSQL + pgvector

The canonical table is `adr_rag_doc_chunks`, added by Alembic revision
`0002_grounded_rag_chunks`:

- columns: `chunk_id`, `session_id`, `run_id`, `model`, `source_url`, `kind`,
  `ord`, `title`, `section`, `chunk_text`, `citations` (JSON list of `[n]`),
  `embedding` (`vector`), `created_at`;
- index: `ix_adr_rag_doc_chunks_session_created` on `(session_id, created_at DESC)`;
- additive only: no `DROP`, no data rewrite, and `downgrade()` is a no-op.
- the table has its own SQLAlchemy metadata (`rag_metadata`) so the core
  baseline `alembic check` stays clean on databases where pgvector is absent.

Apply it with `alembic upgrade head`. `CREATE EXTENSION IF NOT EXISTS vector`
is guarded: if pgvector is unavailable or cannot be created, the migration
creates nothing and exits successfully; `alembic check` stays clean on a
pgvector-enabled database. The application then reports RAG as disabled and
falls back to word-overlap retrieval — it does not crash.

`docker-compose.yml` already uses `pgvector/pgvector:0.8.7-pg16-bookworm` for
the local PostgreSQL service, so no compose change is needed for this PR.

To enable pgvector on a laptop PostgreSQL that lacks it: install the matching
pgvector package for your PG major version (for example `postgresql-16-pgvector`
on Debian/Ubuntu), then as a database superuser run
`CREATE EXTENSION IF NOT EXISTS vector;` in the target database, then re-run
`alembic upgrade head`. This PR does not install anything system-wide.

If the extension was unavailable when `0002` first ran, Alembic has already
stamped that revision. Because `downgrade()` is a no-op, recover without any
data loss with:

```
alembic downgrade 0001_baseline
alembic upgrade head
```

The second `upgrade` then creates the table now that pgvector exists.

## Provenance

`rag/chunking.py` keeps each citation number `[n]` and copies the cited source
URL into `source_url`. Retrieved passages therefore carry `text`, `citations`
and `source_url` end to end, satisfying the #22 provenance rule. The report
step calls `maybe_attach_rag(...)`, which attaches `retrieved_context` only;
`citation_verification` and claim verdicts are left untouched.
