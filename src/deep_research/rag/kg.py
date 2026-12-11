"""Step 4: a small entity knowledge graph over retrievable chunks (dependency-free).

Nodes are entities (acronyms and capitalised names, :func:`extract_entities`);
a chunk links to every entity it mentions, and two entities are neighbours when
they co-occur in a chunk. ``graph_scores`` turns a query into a third ranking
for hybrid retrieval:

* seed entities = entities named in the query (case-insensitive word match);
* a chunk scores 2 per seed entity it mentions plus 1 per *neighbour* of a seed
  (one hop), so a chunk about a related entity is found even when it shares no
  keyword with the query (multi-hop).

The graph is always built from the chunk pool the caller passes in. In the
research path that pool comes from the tenant-scoped index, so the graph can
never mix tenants.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from deep_research.rag.chunking import Chunk
from deep_research.scale.graph import extract_entities

MAX_ENTITIES_PER_CHUNK = 12


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


@dataclass
class EntityGraph:
    chunk_entities: dict[str, set[str]] = field(default_factory=dict)
    entity_chunks: dict[str, set[str]] = field(default_factory=dict)
    neighbours: dict[str, set[str]] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)

    @property
    def counts(self) -> dict[str, int]:
        edges = sum(len(v) for v in self.neighbours.values()) // 2
        return {"entities": len(self.entity_chunks), "chunks": len(self.chunk_entities), "edges": edges}


def build_entity_graph(chunks: Iterable[Chunk]) -> EntityGraph:
    graph = EntityGraph()
    for chunk in chunks:
        names = extract_entities(f"{chunk.title}. {chunk.text}", limit=MAX_ENTITIES_PER_CHUNK)
        keys = {_norm(n) for n in names}
        for name in names:
            graph.labels.setdefault(_norm(name), name)
        graph.chunk_entities[chunk.chunk_id] = keys
        for key in keys:
            graph.entity_chunks.setdefault(key, set()).add(chunk.chunk_id)
            graph.neighbours.setdefault(key, set()).update(keys - {key})
    return graph


def seed_entities(query: str, graph: EntityGraph) -> set[str]:
    words = set(_norm(query).replace(",", " ").replace(".", " ").replace("?", " ").split())
    seeds = {_norm(n) for n in extract_entities(query)} & set(graph.entity_chunks)
    for key in graph.entity_chunks:
        parts = key.split()
        if parts and all(p in words for p in parts):
            seeds.add(key)
    return seeds


def graph_scores(query: str, graph: EntityGraph, chunk_ids: Sequence[str]) -> list[float]:
    seeds = seed_entities(query, graph)
    if not seeds:
        return [0.0] * len(chunk_ids)
    hop = set().union(*(graph.neighbours.get(s, set()) for s in seeds)) - seeds
    out: list[float] = []
    for cid in chunk_ids:
        ents = graph.chunk_entities.get(cid, set())
        out.append(2.0 * len(ents & seeds) + 1.0 * len(ents & hop))
    return out


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


def to_dot(graph: EntityGraph, *, max_nodes: int = 60) -> str:
    """Graphviz DOT of the most connected entities (for the dashboard)."""
    ranked = sorted(graph.entity_chunks, key=lambda k: (-len(graph.entity_chunks[k]), k))[:max_nodes]
    keep = set(ranked)
    lines = ["graph entities {", "  graph [overlap=false, splines=true]; node [shape=ellipse, fontsize=10];"]
    for key in ranked:
        lines.append(f'  "{_esc(key)}" [label="{_esc(graph.labels.get(key, key))}\\n({len(graph.entity_chunks[key])})"];')
    seen: set[tuple[str, str]] = set()
    for key in ranked:
        for other in sorted(graph.neighbours.get(key, set()) & keep):
            pair = (min(key, other), max(key, other))
            if pair not in seen:
                seen.add(pair)
                lines.append(f'  "{_esc(pair[0])}" -- "{_esc(pair[1])}";')
    lines.append("}")
    return "\n".join(lines)


__all__ = ["EntityGraph", "build_entity_graph", "graph_scores", "seed_entities", "to_dot"]
