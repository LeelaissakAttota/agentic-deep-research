"""Step 3: citation guard for LLM-written report text.

An LLM may only add prose to a report when every sentence is backed by a
numbered citation that (a) exists in the report's own ``citations`` list and
(b) is relevant to the sentence by the same content-term test the P5-02
citation verification uses. Anything else is dropped, and only counts and
reasons are recorded - never the dropped text. H5 verdicts are never read or
changed here: this guard is strictly additive.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from deep_research.verification.citation_verification import _citation_index, _relevant

_MARKER = re.compile(r"\[(\d{1,4})\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
MAX_SENTENCES = 12


def split_sentences(text: str) -> list[str]:
    cleaned = " ".join((text or "").split())
    return [s.strip() for s in _SENTENCE.split(cleaned) if s.strip()][:MAX_SENTENCES]


def guard_llm_text(text: str, report: Mapping[str, Any]) -> dict[str, Any]:
    """Return the kept (verified) text plus a non-leaking audit of what was dropped."""
    index = _citation_index(report)
    kept: list[str] = []
    dropped: list[dict[str, Any]] = []
    used: set[int] = set()
    for position, sentence in enumerate(split_sentences(text)):
        numbers = [int(n) for n in _MARKER.findall(sentence)]
        bare = _MARKER.sub("", sentence).strip()
        if not numbers:
            dropped.append({"sentence": position, "reason": "uncited"})
            continue
        unknown = [n for n in numbers if n not in index]
        if unknown:
            dropped.append({"sentence": position, "reason": "unknown_citation", "numbers": unknown})
            continue
        if not any(_relevant(bare, index[n]) for n in numbers):
            dropped.append({"sentence": position, "reason": "irrelevant_citation", "numbers": numbers})
            continue
        kept.append(sentence)
        used.update(numbers)
    if kept and not dropped:
        status = "verified"
    elif kept:
        status = "partially_verified"
    else:
        status = "unverified"
    return {
        "status": status,
        "text": " ".join(kept),
        "kept_sentences": len(kept),
        "dropped": dropped,
        "citations_used": sorted(used),
    }


__all__ = ["guard_llm_text", "split_sentences"]
