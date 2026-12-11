"""Step 4: entity-graph (KG) ranking in hybrid retrieval, hashing embeddings, benchmark, dashboard graph."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from deep_research.memory.embeddings import HashingEmbedder
from deep_research.rag.benchmark import MODES, run_benchmark
from deep_research.rag.chunking import Chunk
from deep_research.rag.config import RagSettings
from deep_research.rag.embedders import build_embedder, embeddings_ready
from deep_research.rag.index import LocalIndex
from deep_research.rag.kg import build_entity_graph, graph_scores, seed_entities, to_dot
from deep_research.rag.service import RagService

ROOT = Path(__file__).resolve().parents[2]


def _chunk(cid: str, text: str, title: str = "") -> Chunk:
    return Chunk(chunk_id=cid, run_id="r1", kind="source", ord=0, text=text, title=title, citations=[1])


CHUNKS = [
    _chunk("a", "Helios Labs develops the Aurora Cell battery."),
    _chunk("b", "The Aurora Cell is built at the Kestrel Plant."),
    _chunk("c", "Heat pumps are efficient."),
]


def test_entity_graph_links_co_occurring_entities() -> None:
    graph = build_entity_graph(CHUNKS)
    assert "aurora cell" in graph.neighbours["helios labs"]
    assert graph.entity_chunks["aurora cell"] == {"a", "b"}
    assert graph.counts["entities"] >= 3


def test_query_seeds_match_case_insensitively() -> None:
    graph = build_entity_graph(CHUNKS)
    assert seed_entities("which factory builds helios labs products?", graph) == {"helios labs"}


def test_multi_hop_chunk_scores_through_a_neighbour() -> None:
    graph = build_entity_graph(CHUNKS)
    scores = dict(zip("abc", graph_scores("Which factory builds Helios Labs products?", graph, ["a", "b", "c"])))
    assert scores["a"] > scores["b"] > scores["c"] == 0.0


def test_no_seed_means_no_graph_signal() -> None:
    graph = build_entity_graph(CHUNKS)
    assert graph_scores("nothing relevant here", graph, ["a", "b", "c"]) == [0.0, 0.0, 0.0]


def test_dot_output_escapes_quotes() -> None:
    graph = build_entity_graph([_chunk("q", 'The "Quote Corp" works with Acme Group.')])
    dot = to_dot(graph)
    assert dot.startswith("graph entities {") and dot.rstrip().endswith("}")
    assert "Quote Corp" in dot


def _service(tmp_path: Path, kg: bool) -> RagService:
    emb = HashingEmbedder(64)
    index = LocalIndex(tmp_path / ("kg" if kg else "nokg"), emb.name)
    index.replace_run("r1", CHUNKS, emb.embed([c.text for c in CHUNKS]), doc_hash="h")
    settings = RagSettings(_env_file=None, enabled=True, embeddings="hashing", index="local", kg=kg, top_k=3)  # type: ignore[call-arg]
    return RagService(settings, emb, index)


def test_kg_flag_adds_the_graph_ranking(tmp_path: Path) -> None:
    on, off = _service(tmp_path, True), _service(tmp_path, False)
    query = "Which factory builds Helios Labs products?"
    hits_on = {h.chunk.chunk_id: h for h in on.search(query)}
    assert hits_on["b"].graph > 0  # reached via the Aurora Cell neighbour
    assert all(h.graph == 0.0 for h in off.search(query))
    assert "+ KG" in on.label and "+ KG" not in off.label


def test_hashing_embeddings_need_no_extra_dependency() -> None:
    settings = RagSettings(_env_file=None, embeddings="hashing", hashing_dim=128)  # type: ignore[call-arg]
    ok, detail = embeddings_ready(settings)
    assert ok and "hashing-128" in detail
    embedder = build_embedder(settings)
    assert embedder is not None and embedder.name == "hashing-128"


def test_benchmark_is_deterministic_and_kg_helps_multi_hop_recall() -> None:
    data = ROOT / "data" / "benchmarks" / "graphrag"
    first, second = run_benchmark(data), run_benchmark(data)
    assert first["summary"] == second["summary"]
    assert set(first["summary"]["all"]) == set(MODES)
    multi = first["summary"]["multi_hop"]
    assert multi["hybrid_kg"]["recall"] >= multi["hybrid"]["recall"]


def test_benchmark_script_prints_a_table(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    import runpy

    out = tmp_path / "r.json"
    module = runpy.run_path(str(ROOT / "scripts" / "benchmark_graphrag.py"), run_name="bench")
    assert module["main"](["--json", str(out)]) == 0
    assert "| multi_hop | hybrid_kg |" in capsys.readouterr().out
    assert out.exists()


def test_dashboard_entity_graph_from_saved_runs() -> None:
    from deep_research.dashboard.core import entity_graph

    runs: list[dict[str, Any]] = [
        {
            "run_id": "r1",
            "result": {
                "report": {
                    "title": "Battery",
                    "content": "Helios Labs develops the Aurora Cell. The Aurora Cell is built at Kestrel Plant.",
                    "claims": [],
                    "citations": [],
                }
            },
        }
    ]
    graph = entity_graph(runs)
    assert graph.counts["chunks"] >= 1


@pytest.mark.asyncio
async def test_main_research_path_reports_kg_retrieval(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from uuid import uuid4

    from deep_research.api.research_service import ResearchApplication, ResearchSubmission
    from deep_research.core.config import Settings
    from deep_research.domain.research.research_state import ResearchState

    monkeypatch.setenv("ADR_RAG_ENABLED", "true")
    monkeypatch.setenv("ADR_RAG_RESEARCH_CONTEXT", "true")
    monkeypatch.setenv("ADR_RAG_KG", "true")
    service = _service(tmp_path, True)
    seen: list[Any] = []

    def _build(settings: Any, **kwargs: Any) -> RagService:
        seen.append((settings.kg, kwargs.get("tenant_id")))
        return service

    monkeypatch.setattr("deep_research.rag.service.build_grounded_service", _build)

    class _Orch:
        def __init__(self) -> None:
            self.state = ResearchState(request_id=uuid4(), status="completed")
            self.state.metadata["report"] = {"title": "t", "content": "c"}
            self.prior_work: list[str] = []
            self.step_gate: Any = None

        async def start_research(self, request: Any) -> ResearchState:
            return self.state

    app = ResearchApplication(Settings(_env_file=None), session_repository=None)
    orch = _Orch()
    monkeypatch.setattr(app, "_build_orchestrator", lambda: orch)
    await app.submit(ResearchSubmission(objective="Which factory builds Helios Labs products?"))
    assert seen == [(True, None)]
    assert orch.prior_work and all("(advisory, not evidence)" in line for line in orch.prior_work)
    info = orch.state.metadata["report"]["rag_context"]
    assert info["kg"] is True and "+ KG" in info["retrieval"] and info["advisory_hits"] == len(orch.prior_work)
