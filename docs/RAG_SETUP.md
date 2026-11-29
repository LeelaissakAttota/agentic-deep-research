# RAG setup — hybrid retrieval over your own research history

RAG is **opt-in**. It adds BM25 + vector retrieval to "Ask this report" and the Knowledge Base, and (optionally) gives a new research run advisory context from earlier reports. It never turns retrieved text into evidence for a new claim.

## One-command setup

```bash
python -m pip install -e ".[rag]"
export ADR_RAG_ENABLED=true          # or set it in .env
python -m deep_research.cli setup-rag
```

`setup-rag` checks that the `rag` extra is installed, builds the service, indexes any saved `dashboard_runs/*.json` reports, and prints the resolved index (`pgvector` when `ADR_DATABASE_URL` and the extension are available, otherwise local FAISS/numpy).

## Manual steps (if you prefer)

```bash
python -m pip install -e ".[rag]"
alembic upgrade head                 # adds adr_rag_doc_chunks (pgvector path)
deep-research rag-backfill            # index saved reports; --force to re-index
```

## Configuration (`.env`)

| Variable | Default | Meaning |
|---|---|---|
| `ADR_RAG_ENABLED` | `false` | turn retrieval on for chat / Knowledge Base |
| `ADR_RAG_INDEX` | `auto` | `auto`, `local`, or `pgvector` |
| `ADR_RAG_EMBEDDINGS` | `local` | `local` (sentence-transformers) or `api` (free embeddings endpoint) |
| `ADR_RAG_RESEARCH_CONTEXT` | `false` | inject prior-run RAG hits into new research (advisory only) |
| `ADR_RAG_AUTO_INDEX` | `false` | index each finished report automatically |
| `ADR_RAG_BACKFILL_ON_START` | `false` | index saved runs once when the control API starts |
| `ADR_RAG_MAX_CONTEXT_CHARS` | `3000` | bounded prior-work context size |

## Self-check

```bash
deep-research rag-eval --sample 5
```

Holds out saved reports, queries each with its own objective, and reports how often its chunks were retrieved. This is an advisory diagnostic, not a quality claim about generated reports.

## What RAG can and cannot do

- **Can:** find related claims and sources across earlier reports; give bounded, labelled prior-work context to planning/research; keep citations and provenance.
- **Cannot:** prove a new claim, replace live source verification, or spend money (default local/free embeddings only).
- Retrieved context is marked advisory; verification verdicts and claim confidence are never promoted by retrieval.

## MCP / external applications

An opt-in stdio MCP server exposes read-only tools to another application:

```bash
export ADR_MCP_ENABLED=true          # opt-in
export ADR_MCP_WRITE=true            # only if you also want rag_backfill from MCP
deep-research-mcp
```

Tools: `rag_search`, `list_runs`, `get_report`, `rag_status` (read-only), plus `rag_backfill` when `ADR_MCP_WRITE=true`. It uses JSON-RPC 2.0 over stdin/stdout, opens no socket, and never prints keys. `tools/list` derives descriptions from the same typed tool contracts used by the local registry.
