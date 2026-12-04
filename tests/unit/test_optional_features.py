"""A-07: required optional-feature packages must be installed in the CI job.

In the all-extras CI job (``ADR_REQUIRE_ALL_EXTRAS=1``) these tests deliberately fail
(never skip) when a required package is missing. Jobs and local runs that install
only a subset of extras skip the "everything installed" assertion (Step 6).
External-service tests retain their legitimate skip behavior elsewhere.
"""

from __future__ import annotations

import importlib.util
import os

import pytest

REQUIRED = {
    "dashboard": ["streamlit", "altair"],
    "export": ["fpdf", "docx", "pptx"],
    "rag": ["sentence_transformers", "faiss", "numpy"],
    "media": ["faster_whisper", "yt_dlp", "av"],
    "ocr": ["rapidocr_onnxruntime", "pytesseract"],
    "s3": ["boto3"],
    "memory": ["chromadb"],
    "queue": ["rq", "redis"],
    "tracing": ["opentelemetry"],
    "graph": ["networkx", "neo4j"],
}


def _importable(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


@pytest.mark.skipif(os.environ.get("ADR_REQUIRE_ALL_EXTRAS") != "1",
                    reason="only meaningful where every extra is installed: the CI optional-features job "
                           "sets ADR_REQUIRE_ALL_EXTRAS=1 (the default job installs test+dashboard only)")
def test_all_required_optional_packages_installed():
    missing = {extra: [p for p in pkgs if not _importable(p)] for extra, pkgs in REQUIRED.items()}
    missing = {k: v for k, v in missing.items() if v}
    assert not missing, f"missing optional packages in CI environment: {missing}"


def test_feature_modules_importable():
    modules = [
        "deep_research.dashboard.app",
        "deep_research.export",
        "deep_research.rag.service",
        "deep_research.media.pipeline",
        "deep_research.tools.ocr",
        "deep_research.scale.storage",
        "deep_research.memory.research_memory",
        "deep_research.scale.queue",
        "deep_research.observability.metrics",
        "deep_research.scale.graphrag",
    ]
    for mod in modules:
        assert importlib.util.find_spec(mod) is not None, mod
