"""``ADR_RAG_*`` settings. Every default keeps RAG off and local."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from deep_research.memory.reranker import DEFAULT_RERANK_MODEL

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_LOCAL_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_API_BASE = "https://openrouter.ai/api/v1"
DEFAULT_API_MODEL = "nvidia/nemotron-3-embed-1b:free"


class RagSettings(BaseSettings):
    enabled: bool = Field(default=False, description="turn hybrid RAG on for follow-up chat and the Knowledge Base")
    embeddings: Literal["local", "api", "hashing"] = Field(default="local", description="local sentence-transformers or an "
                                                "OpenAI-compatible /embeddings endpoint (free models only)")
    model: str = Field(default=DEFAULT_LOCAL_MODEL, min_length=1, max_length=200)
    api_base: str = Field(default=DEFAULT_API_BASE, max_length=300)
    api_model: str = Field(default=DEFAULT_API_MODEL, min_length=1, max_length=200)
    api_key: SecretStr | None = Field(default=None, description="defaults to DEEP_RESEARCH_OPENROUTER_API_KEY")
    index: Literal["auto", "local", "pgvector"] = Field(default="auto", description="auto = pgvector when "
                                                         "ADR_DATABASE_URL is set and the extension exists, else local")
    index_dir: str = Field(default=str(Path("data") / "rag"))
    chunk_words: int = Field(default=120, ge=20, le=1000)
    overlap_words: int = Field(default=30, ge=0, le=500)
    top_k: int = Field(default=6, ge=1, le=50)
    min_similarity: float = Field(default=0.35, ge=0.0, le=1.0)
    timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    # P2-04: optional reranking of fused candidates. Off by default (backwards compatible).
    rerank: Literal["off", "lexical", "cross_encoder"] = Field(default="off", description="off keeps existing ranking")
    rerank_model: str = Field(default=DEFAULT_RERANK_MODEL, min_length=1, max_length=200)
    # Deeper research: reuse prior reports as advisory context before planning.
    hashing_dim: int = Field(default=256, ge=8, le=4096, description="dimension for embeddings=hashing")
    kg: bool = Field(default=False, description="add entity-graph (KG) ranking to hybrid retrieval")
    research_context: bool = Field(default=False, description="inject prior-run RAG hits into the research context")
    auto_index: bool = Field(default=False, description="index each finished report automatically")
    backfill_on_start: bool = Field(default=False, description="index saved dashboard runs on service startup")
    max_context_chars: int = Field(default=3000, ge=200, le=20000)

    model_config = SettingsConfigDict(
        env_file=os.environ.get("DEEP_RESEARCH_ENV_FILE") or ".env",
        env_file_encoding="utf-8",
        env_prefix="ADR_RAG_",
        case_sensitive=False,
        extra="ignore",
    )
