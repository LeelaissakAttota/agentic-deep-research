"""
Analysis/Synthesis Agent abstraction for processing research evidence.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict

from deep_research.context.context_builder import AgentContext
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim, claim_id


class AnalysisAgent(ABC):
    """
    Abstract base class for analysis/synthesis agents that process raw research
    findings to extract evidence and form claims.
    """

    @abstractmethod
    async def analyze(
        self,
        state: ResearchState,
        plan: ResearchPlan,
        context: AgentContext | None = None,
    ) -> Dict[str, Any]:
        """
        Analyze the collected evidence and synthesize findings.

        Args:
            state: Current research state containing gathered evidence
            plan: The research plan that guided the research

        Returns:
            A dictionary containing analysis results, such as:
            - claims: List of claims formed
            - evidence: List of evidence used
            - summary: Text summary of findings
            - gaps: Identified information gaps
        """
        pass


class DeterministicAnalysisAgent(AnalysisAgent):
    """
    Deterministic implementation of AnalysisAgent for Phase 2.
    Creates simple claims from evidence for demonstration.
    """

    async def analyze(
        self,
        state: ResearchState,
        plan: ResearchPlan,
        context: AgentContext | None = None,
    ) -> Dict[str, Any]:
        """
        Perform deterministic analysis on the gathered evidence.
        For Phase 2, we create simple claims based on the evidence IDs.
        """
        # In a real implementation, we would process the actual evidence
        # For Phase 2, we'll create some mock claims and evidence

        # Synthetic demo claims carry ZERO confidence: evidence ids produced by
        # the demo tool are placeholders, never real corroboration.
        claims = []
        for evidence_id in state.gathered_evidence:
            text = f"Demo claim based on synthetic evidence {evidence_id}"
            claim = Claim(
                id=claim_id(state.id, text),
                text=text,
                supported_by=[evidence_id],
                confidence=0.0,
            )
            claims.append(claim)

        # If we have no evidence, create a default claim
        if not claims:
            text = "Demo: no evidence gathered, no claims supported."
            claim = Claim(
                id=claim_id(state.id, text),
                text=text,
                supported_by=[],
                confidence=0.0,
            )
            claims.append(claim)

        analysis = {
            "claims": claims,
            "evidence_gathered": state.gathered_evidence,
            "summary": (
                f"DEMO ANALYSIS (synthetic, confidence 0): formed {len(claims)} demo claims "
                f"from {len(state.gathered_evidence)} placeholder evidence items."
            ),
            "gaps": ["More evidence needed for comprehensive analysis"] if len(state.gathered_evidence) < 2 else [],
        }
        self._attach_demo_findings(state)
        return analysis

    @staticmethod
    def _attach_demo_findings(state: ResearchState) -> None:
        """Attach synthetic fixture findings so an offline report has citations.

        Only the offline deterministic path calls this agent. Real findings
        registered by a research agent always win, so a live-like run never has
        its evidence replaced. The fixture loader is network-free and every
        entry is explicitly labelled synthetic.
        """
        existing = state.metadata.get("live_findings")
        if isinstance(existing, list) and existing:
            return
        from deep_research.demo.sources import demo_live_findings

        objective = state.metadata.get("objective") if isinstance(state.metadata, dict) else None
        findings = demo_live_findings(str(objective) if isinstance(objective, str) else None)
        if findings:
            state.metadata["live_findings"] = findings
