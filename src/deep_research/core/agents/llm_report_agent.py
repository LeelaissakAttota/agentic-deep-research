"""Step 3: LLM report agent - the fifth agent that can run on a real model.

It always builds the full deterministic report first (claims, citations, H5
claim verification, citation verification: all unchanged), then asks the model
for a short executive summary that must cite the report's own numbered sources.
The summary passes through :func:`guard_llm_text`; only citation-backed,
relevant sentences are inserted, as a clearly labelled advisory section. Any
model failure or budget stop leaves the deterministic report untouched. The
outcome is recorded only in ``report["llm_summary"]`` (the planner/evaluator
decision log is left exactly as before).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any, Dict

from deep_research.core.agents.llm_support import (
    AgentDecisionError,
    ask_json,
    clean_text,
    wrap_untrusted,
)
from deep_research.core.agents.report_agent import DeterministicReportAgent, insert_section
from deep_research.domain.research.research_state import ResearchState
from deep_research.models.model_gateway import ModelGateway
from deep_research.runtime.contracts import RuntimeControlError
from deep_research.verification.llm_citation_guard import guard_llm_text

MAX_PROMPT_CITATIONS = 12
SECTION_TITLE = "## Executive summary (LLM-written, citation-checked, advisory)"


class LlmReportAgent(DeterministicReportAgent):
    def __init__(
        self,
        gateway: ModelGateway,
        *,
        timeout_seconds: float = 40.0,
        max_tokens: int = 700,
        budget_hook: Callable[[str], None] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.gateway = gateway
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens
        self.budget_hook = budget_hook

    async def generate_report(
        self,
        state: ResearchState,
        analysis_result: Dict[str, Any],
        context: Any = None,
        plan: Any = None,
        plans: Sequence[Any] | None = None,
    ) -> Dict[str, Any]:
        report = await super().generate_report(state, analysis_result, context, plan, plans)
        citations = [c for c in report.get("citations") or [] if isinstance(c, dict) and c.get("number")]
        if not citations:
            report["llm_summary"] = {"status": "skipped", "reason": "no_citations"}
            return report
        try:
            if self.budget_hook is not None:
                self.budget_hook("report_summary")
            reply, model_id = await ask_json(
                self.gateway,
                self._prompt(report, citations),
                max_tokens=self.max_tokens,
                timeout_seconds=self.timeout_seconds,
                operation="report_summary",
            )
        except RuntimeControlError:
            # Budget/rate-limit/control failures must stop the run, not degrade
            # the executive summary.
            raise
        except AgentDecisionError as exc:
            report["llm_summary"] = {"status": "failed", "reason": exc.reason}
            return report
        except Exception as exc:  # noqa: BLE001 - budget stop / provider bug: keep the deterministic report
            report["llm_summary"] = {"status": "failed", "reason": type(exc).__name__}
            return report
        guarded = guard_llm_text(clean_text(reply.get("summary"), max_len=4_000), report)
        guarded["model_id"] = model_id
        report["llm_summary"] = guarded
        if guarded["kept_sentences"]:
            insert_section(report, f"{SECTION_TITLE}\n\n{guarded['text']}")
        return report

    @staticmethod
    def _prompt(report: Dict[str, Any], citations: list[dict[str, Any]]) -> str:
        sources = [
            {
                "number": c.get("number"),
                "title": clean_text(c.get("title"), max_len=160),
                "excerpt": clean_text(c.get("excerpt"), max_len=500),
            }
            for c in citations[:MAX_PROMPT_CITATIONS]
        ]
        claims = [clean_text(c.get("text"), max_len=240) for c in report.get("claims") or [] if isinstance(c, dict)]
        return (
            "Write a 3-6 sentence executive summary of the research below.\n"
            "Rules: every sentence MUST end with one or more citation markers like [1] that refer to the "
            "numbered sources; use only facts stated in those sources; no uncited sentence.\n"
            'Reply with JSON only: {"summary": "..."}\n\n'
            f"Title: {clean_text(report.get('title'), max_len=200)}\n"
            f"Claims: {json.dumps(claims[:15])}\n"
            f"Sources:\n{wrap_untrusted(json.dumps(sources, ensure_ascii=False))}"
        )


__all__ = ["LlmReportAgent", "SECTION_TITLE"]
