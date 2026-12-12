"""
Report Agent abstraction for generating final research reports.
"""

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any, Dict, List

from deep_research.context.context_builder import AgentContext
from deep_research.observability.logging import get_logger
from deep_research.domain.research.research_plan import ResearchPlan
from deep_research.demo import DEMO_BANNER
from deep_research.domain.research.research_state import ResearchState
from deep_research.evidence.claim import Claim
from deep_research.evidence.scoring import apply_scores, claim_scores, score_citations

_logger = get_logger(__name__)


def maybe_attach_rag(report: Dict[str, Any], rag: Any | None, query: str, *, session_id: str | None = None) -> Dict[str, Any]:
    """Add retrieved context to a report; never modify verification verdicts."""
    from deep_research.rag.grounding import attach_retrieved_context

    try:
        return attach_retrieved_context(report, rag, query, session_id=session_id)
    except Exception as exc:  # noqa: BLE001 - additive retrieval must not break a report
        report["rag_context_error"] = {"error_type": type(exc).__name__}
        return report


class ReportAgent(ABC):
    """
    Abstract base class for report agents that generate final traceable reports
    from validated evidence and claims.
    """

    @abstractmethod
    async def generate_report(
        self,
        state: ResearchState,
        analysis_result: Dict[str, Any],
        context: AgentContext | None = None,
        plan: ResearchPlan | None = None,
        plans: Sequence[ResearchPlan] | None = None,
    ) -> Dict[str, Any]:
        """
        Generate a final report from the research state and analysis results.

        Args:
            state: The final research state
            analysis_result: The results from the analysis/synthesis phase
            context: Optional bounded working context
            plan: Optional active research plan, used for question-level coverage
            plans: Optional full plan history, used to preserve earlier objectives

        Returns:
            A dictionary representing the report, which may include:
            - title: Report title
            - content: Main content of the report
            - citations: List of citations
            - metadata: Additional metadata
        """
        pass


def report_title(state: ResearchState, max_len: int = 120) -> str:
    """Human-readable title: the research objective when known, else the request id."""
    objective = state.metadata.get("objective") if isinstance(state.metadata, dict) else None
    if isinstance(objective, str) and objective.strip():
        text = " ".join(objective.split())
        if len(text) > max_len:
            text = text[: max_len - 1].rstrip() + "…"
        return f"Research Report: {text}"
    return f"Research Report for Request {state.request_id}"


class DeterministicReportAgent(ReportAgent):
    """
    Deterministic implementation of ReportAgent for Phase 2.
    Creates a simple report based on the analysis results.

    With a ``verifier`` (``deep_research.verification.ClaimVerifier``) every
    cited claim of a live report is fact-checked against the excerpts of the
    sources it cites and a "Claim verification" section is added.
    """

    def __init__(
        self,
        verifier: Any | None = None,
        *,
        live_verify: bool = False,
        live_verify_max_sources: int = 5,
        live_fetcher: Any | None = None,
        synthetic: bool = True,
        claim_verification_enabled: bool | None = None,
        rag: Any | None = None,
        rag_session_id: str | None = None,
        publication_mode: str = "verified",
    ) -> None:
        self.verifier = verifier
        self.live_verify = live_verify
        self.live_verify_max_sources = live_verify_max_sources
        self.live_fetcher = live_fetcher
        # Offline/deterministic reports are synthetic by default. Live runs pass
        # synthetic=False explicitly; a caller that forgets gets the honest label.
        self.synthetic = synthetic
        # None => follow DEEP_RESEARCH_CLAIM_VERIFICATION_ENABLED (on by default, H5).
        self.claim_verification_enabled = claim_verification_enabled
        if publication_mode not in {"verified", "draft"}:
            raise ValueError("publication_mode must be 'verified' or 'draft'")
        self.publication_mode = publication_mode
        self.rag = rag
        self.rag_session_id = rag_session_id

    async def generate_report(  # noqa: C901 - sequential additive advisory sections, each fail-safe
        self,
        state: ResearchState,
        analysis_result: Dict[str, Any],
        context: AgentContext | None = None,
        plan: ResearchPlan | None = None,
        plans: Sequence[ResearchPlan] | None = None,
    ) -> Dict[str, Any]:
        """
        Generate a deterministic report.
        For Phase 2, we create a simple report with the analysis summary and a list of claims.
        """
        claims: List[Claim] = analysis_result.get("claims", [])
        summary = analysis_result.get("summary", "No analysis available.")

        # Create a simple report
        report = {
            "title": report_title(state),
            "content": summary,
            "claims": [
                {
                    "id": str(claim.id),
                    "text": claim.text,
                    "evidence_ids": [str(eid) for eid in claim.supported_by],
                    "confidence": claim.confidence,
                }
                for claim in claims
            ],
            "evidence_gathered": [str(eid) for eid in state.gathered_evidence],
            "sources_consulted": [str(sid) for sid in state.consulted_sources],
            "iteration_count": state.iteration_number,
            "status": state.status,
        }

        report["citations"] = []
        findings = state.metadata.get("live_findings")
        if isinstance(findings, list) and findings:
            excerpts = _apply_live_findings(report, findings)
            if report.get("citations"):
                try:
                    await self._verify(report, excerpts)
                except Exception as exc:
                    # Verification is advisory: a failed judge/fetcher must not
                    # destroy an otherwise complete report. Type only in logs.
                    error_type = type(exc).__name__
                    _logger.warning("verification_failed", operation="verification", error_type=error_type)
                    report["verification_error"] = {"operation": "verification", "error_type": error_type}

        # P5-04: build the claim-to-evidence map BEFORE citation verification
        # so that layer can see resolved evidence links. It reuses real
        # identifiers/provenance already on the report; a failure never breaks
        # the base report and never leaks claim text into diagnostics.
        try:
            from deep_research.verification.claim_evidence_map import (
                build_claim_evidence_map,
                claim_evidence_map_markdown,
            )

            mapping = build_claim_evidence_map(state, analysis_result, report)
            report["claim_evidence_map"] = mapping
            if mapping["summary"]["total_claims"]:
                insert_section(report, claim_evidence_map_markdown(mapping))
                mapping["markdown_inserted"] = True
            else:
                mapping["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("claim_evidence_map_failed", operation="claim_evidence_map", error_type=error_type)
            report["claim_evidence_map_error"] = {"operation": "claim_evidence_map", "error_type": error_type}

        # P5-02: additive, advisory citation verification. It reuses the
        # verification verdicts and numbered citations already on the report;
        # a missing or irrelevant citation is reported, never silently accepted.
        try:
            from deep_research.verification.citation_verification import (
                build_citation_verification,
                citation_verification_markdown,
            )

            citation_check = build_citation_verification(report)
            report["citation_verification"] = citation_check
            if citation_check["summary"]["claims_checked"]:
                insert_section(report, citation_verification_markdown(citation_check))
                citation_check["markdown_inserted"] = True
            else:
                citation_check["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("citation_verification_failed", operation="citation_verification", error_type=error_type)
            report["citation_verification_error"] = {"operation": "citation_verification", "error_type": error_type}

        # P5-01: additive, advisory source-credibility signals. Every signal is
        # traceable to a retrieved citation field; no numeric score is invented
        # and a domain tier alone is never sufficient.
        try:
            from deep_research.verification.source_credibility import (
                build_source_credibility,
                source_credibility_markdown,
            )

            credibility = build_source_credibility(report)
            report["source_credibility"] = credibility
            if credibility["summary"]["sources_reviewed"]:
                insert_section(report, source_credibility_markdown(credibility))
                credibility["markdown_inserted"] = True
            else:
                credibility["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("source_credibility_failed", operation="source_credibility", error_type=error_type)
            report["source_credibility_error"] = {"operation": "source_credibility", "error_type": error_type}

        # P6-03: additive, advisory freshness check. Uses a deterministic
        # offline reference time; undated and stale sources are labelled.
        try:
            from deep_research.verification.freshness import build_freshness, freshness_markdown

            freshness = build_freshness(report)
            report["freshness"] = freshness
            if freshness["summary"]["sources_reviewed"]:
                insert_section(report, freshness_markdown(freshness))
                freshness["markdown_inserted"] = True
            else:
                freshness["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("freshness_check_failed", operation="freshness", error_type=error_type)
            report["freshness_error"] = {"operation": "freshness", "error_type": error_type}

        # P6-05: additive, advisory source deduplication. Groups repeated
        # sources by stable fingerprint; contradictions are preserved.
        try:
            from deep_research.verification.source_dedup import build_source_dedup, source_dedup_markdown

            dedup = build_source_dedup(report)
            report["source_dedup"] = dedup
            if dedup["summary"]["citations_reviewed"]:
                insert_section(report, source_dedup_markdown(dedup))
                dedup["markdown_inserted"] = True
            else:
                dedup["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("source_dedup_failed", operation="source_dedup", error_type=error_type)
            report["source_dedup_error"] = {"operation": "source_dedup", "error_type": error_type}

        # P5-06: additive, advisory coverage. A failure never breaks the base
        # report, but it must be observable through a bounded diagnostic.
        try:
            from deep_research.verification.coverage import build_coverage, coverage_markdown

            coverage = build_coverage(
                state,
                analysis_result,
                report,
                plan=plan,
                plans=plans,
                synthetic=self.synthetic,
            )
            report["coverage"] = coverage
            objective = state.metadata.get("objective") if isinstance(state.metadata, dict) else None
            has_question = plan is not None or bool(plans) or (isinstance(objective, str) and bool(objective.strip()))
            reportable = (
                has_question or bool(coverage.get("gaps")) or bool(coverage.get("unverified_claims")) or bool(report.get("partial"))
            )
            if reportable:
                insert_section(report, coverage_markdown(coverage))
                coverage["markdown_inserted"] = True
            else:
                coverage["markdown_inserted"] = False
        except Exception as exc:
            # Only operation and exception type are emitted: no exception
            # message, gap/claim text, credential or stack trace can leak.
            error_type = type(exc).__name__
            _logger.warning("evidence_coverage_failed", operation="evidence_coverage", error_type=error_type)
            report["coverage_error"] = {"operation": "evidence_coverage", "error_type": error_type}
            existing = report.get("coverage")
            if isinstance(existing, dict):
                existing["markdown_inserted"] = False

        # P5-07: additive, advisory grounding check. It reads the artifacts
        # above and never modifies them; every report claim receives one of the
        # documented grounding statuses. Failures stay bounded and non-blocking.
        try:
            from deep_research.verification.grounding_guard import build_grounding, grounding_markdown

            grounding = build_grounding(report, state)
            report["grounding"] = grounding
            if grounding["summary"]["claims_total"]:
                insert_section(report, grounding_markdown(grounding))
                grounding["markdown_inserted"] = True
            else:
                grounding["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("grounding_guard_failed", operation="grounding_guard", error_type=error_type)
            report["grounding_error"] = {"operation": "grounding_guard", "error_type": error_type}

        # P8-04: additive, advisory-only criticism. It reads the artifacts above
        # and never modifies them; a failure never blocks report generation and
        # never leaks claim text, source text or exception messages into logs.
        try:
            from deep_research.verification.critic import build_critic, critic_markdown

            critic = build_critic(report)
            report["critic"] = critic
            if critic["summary"]["claims_reviewed"]:
                insert_section(report, critic_markdown(critic))
                critic["markdown_inserted"] = True
            else:
                critic["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("critic_failed", operation="critic", error_type=error_type)
            report["critic_error"] = {"operation": "critic", "error_type": error_type}

        # P5-05: additive, advisory quality evaluation. Built last so every
        # dimension reads completed artifacts (coverage, grounding, critic).
        try:
            from deep_research.verification.quality_evaluation import (
                build_quality_evaluation,
                quality_evaluation_markdown,
            )

            quality = build_quality_evaluation(report)
            report["quality_evaluation"] = quality
            has_data = any(level != "unknown" for level in quality["summary"].values())
            if has_data:
                insert_section(report, quality_evaluation_markdown(quality))
                quality["markdown_inserted"] = True
            else:
                quality["markdown_inserted"] = False
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("quality_evaluation_failed", operation="quality_evaluation", error_type=error_type)
            report["quality_evaluation_error"] = {"operation": "quality_evaluation", "error_type": error_type}

        # P5-03: additive, advisory contradiction detection. Every conflict
        # keeps both conflicting claims and their evidence ids; nothing is
        # merged or rewritten. The live-verification path already renders a
        # contradiction section, so this one is skipped there to avoid a
        # duplicate. Failures never block the base report.
        try:
            from deep_research.verification.contradictions import (
                build_contradictions,
                contradictions_report_markdown,
            )

            conflicts = build_contradictions(report)
            report["contradiction_advisory"] = conflicts
            insert = bool(conflicts["summary"]["conflict_count"]) and "contradictions" not in report
            if insert:
                insert_section(report, contradictions_report_markdown(conflicts))
            conflicts["markdown_inserted"] = insert
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("contradiction_detection_failed", operation="contradictions", error_type=error_type)
            report["contradiction_advisory_error"] = {"operation": "contradictions", "error_type": error_type}

        # FV-11: publication gate. This is the last deterministic check before
        # the report is handed to the supervisor/persistence layer. It must not
        # raise on bad input: a gate failure is itself a blocked publication.
        # Expose the synthetic label first so the gate can exempt offline/demo
        # reports that carry no claim records; the banner is applied last.
        report["synthetic"] = self.synthetic
        try:
            from deep_research.verification.publication_gate import apply_publication_gate

            apply_publication_gate(report, state, mode=self.publication_mode)
        except Exception as exc:
            error_type = type(exc).__name__
            _logger.warning("publication_gate_failed", operation="publication_gate", error_type=error_type)
            report["publication_gate_error"] = {"operation": "publication_gate", "error_type": error_type}
            report["publication"] = {
                "schema_version": "1.0",
                "task": "FV-11",
                "mode": self.publication_mode,
                "status": "blocked",
                "verified": False,
                "error": {"operation": "publication_gate", "error_type": error_type},
            }
            report["publication_status"] = "blocked"
            report["verified"] = False
            content = str(report.get("content") or "")
            notice = "## Evidence Publication Gate\n\n**Status: blocked — this report is NOT verified.**"
            report["content"] = f"{content}\n\n{notice}" if content.strip() else notice

        # A-13: evidence/claim scores are part of every report, not just the
        # live-findings path. RAG claim chunks, GraphRAG and the dashboard read
        # `claim_scores`; without this an offline/deterministic report silently
        # produced no claim text there. Applied last so the advisory sections
        # above are built exactly as before; `apply_scores` is additive and
        # idempotent (a report that already has scores keeps them unchanged).
        # H1: synthetic reports must be unmistakable even when exported or read
        # without the surrounding product UI. Applied last so no advisory stage
        # can overwrite the banner.
        if self.synthetic:
            report["synthetic"] = True
            report["research_mode"] = "offline"
            content = str(report.get("content") or "").strip()
            report["content"] = f"**{DEMO_BANNER}**\n\n{content}" if content else f"**{DEMO_BANNER}**"
        else:
            report.setdefault("synthetic", False)
            report.setdefault("research_mode", "live")

        apply_scores(report)
        objective = state.metadata.get("objective") if isinstance(state.metadata, dict) else None
        query = str(objective or report.get("title") or "")
        report = maybe_attach_rag(report, self.rag, query, session_id=self.rag_session_id)
        return report

    async def _verify(self, report: Dict[str, Any], excerpts: Dict[int, str]) -> None:
        from deep_research.core.config import settings
        from deep_research.verification.contradictions import contradictions_markdown, find_contradictions
        from deep_research.verification.fact_check import ClaimVerifier, extract_claims, verification_markdown
        from deep_research.verification.claim_verification_policy import apply_claim_verification_policy

        verifier = self.verifier or ClaimVerifier()
        claims = extract_claims(str(report.get("content") or ""))
        # Best-effort: a slow judge must never fail the whole report.
        result = await asyncio.wait_for(verifier.verify(claims, excerpts), timeout=20.0)
        # H5: on by default; a failed judge must never leave a "supported" claim behind.
        enabled = self.claim_verification_enabled
        if enabled is None:
            enabled = bool(settings.claim_verification_enabled)
        apply_claim_verification_policy(result, enabled=enabled)
        report["verification"] = result
        conflicts = find_contradictions(claims, result)
        report["contradictions"] = conflicts
        if self.live_verify and self.live_fetcher is not None:
            from deep_research.verification.live import live_verify

            try:
                report["live_verification"] = await live_verify(
                    report,
                    excerpts,
                    fetcher=self.live_fetcher,
                    max_sources=self.live_verify_max_sources,
                )
            except Exception as exc:
                error_type = type(exc).__name__
                _logger.warning("live_verification_failed", operation="live_verification", error_type=error_type)
                report["live_verification_error"] = {"operation": "live_verification", "error_type": error_type}
        insert_section(report, verification_markdown(result))
        insert_section(report, contradictions_markdown(conflicts, claim_count=len(claims)))
        from deep_research.verification.charts import build_charts, charts_markdown

        report["charts"] = build_charts(report)
        if report["charts"]:
            insert_section(report, charts_markdown(report["charts"]))


_CITE = r"\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\]"
_HEADING_PREFIXES = (
    "understand the fundamentals of",
    "identify recent trends and advances in",
    "determine the significance and impact of",
    "extract evidence from the provided",
    "gather information to address the gap:",
)


_TRANSLATE = str.maketrans(
    {"\u3010": "[", "\u3011": "]", "\uff3b": "[", "\uff3d": "]", "\u202f": " ", "\u00a0": " ", "\u2009": " ", "\u2011": "-", "\u2010": "-"}
)


def normalize_text(text: str) -> str:
    """Map full-width citation brackets and exotic spaces/hyphens from LLM output to ASCII."""
    import re

    text = text.translate(_TRANSLATE)
    # "[1][4]" -> "[1, 4]" so adjacent markers renumber as one group
    return re.sub(r"\](\s*)\[(?=\d)", ", ", text)


def section_heading(finding: Dict[str, Any]) -> str:
    """Concise heading: planner section label, else a keyword heading derived from the task objective."""
    section = finding.get("section")
    if isinstance(section, str) and section.strip():
        return section.strip()
    objective = str(finding.get("objective") or "").strip()
    lowered = objective.lower()
    for prefix, label in zip(
        _HEADING_PREFIXES, ("Fundamentals", "Recent developments", "Significance and impact", "Attachment", "Follow-up")
    ):
        if lowered.startswith(prefix):
            return label
    words = objective.split()
    return " ".join(words[:6]) + ("..." if len(words) > 6 else "") if words else "Findings"


def insert_section(report: Dict[str, Any], section: str) -> None:
    """Insert a Markdown section before the report's "## Sources" list (or append when there is none)."""
    content = str(report.get("content") or "")
    marker = "\n\n## Sources\n"
    if marker in content:
        head, tail = content.split(marker, 1)
        report["content"] = f"{head}\n\n{section}{marker}{tail}"
    else:
        report["content"] = f"{content}\n\n{section}" if content else section


def _apply_live_findings(report: Dict[str, Any], findings: List[Any]) -> Dict[int, str]:
    """Render live-mode syntheses with globally numbered citations.

    Each task's ``[n]`` markers refer to its own source list; they are
    renumbered into one report-wide citation list so ``[n]`` in the content
    always matches ``citations[n-1]``. Attachment sources (no URL) are cited
    by label and listed first in their section's source order.
    """
    builder = _CitationBuilder()
    sections: List[str] = []
    attachments: List[str] = []
    models: List[str] = []
    for finding in findings:
        if not isinstance(finding, dict):
            continue
        if finding.get("kind") == "attachment":
            attachments.append(_attachment_line(finding))
            continue
        mapping = builder.map_sources(finding.get("sources") or [])
        summary = builder.renumber(normalize_text(str(finding.get("summary") or "").strip()), mapping)
        sections.append(f"## {section_heading(finding)}\n\n{summary}")
        model_id = finding.get("model_id")
        if isinstance(model_id, str) and model_id and model_id not in models:
            models.append(model_id)
    if not sections and not attachments:
        return {}
    parts: List[str] = []
    if attachments:
        parts.append("## Attached files\n\n" + "\n".join(attachments))
    parts.extend(sections)
    citations = builder.citations
    score_citations(citations)
    if citations:
        parts.append("## Sources\n\n" + "\n".join(_citation_line(c) for c in citations))
    report["content"] = "\n\n".join(parts)
    report["citations"] = citations
    report["sources"] = citations
    report["claim_scores"] = claim_scores(report["content"], citations)
    report["models_used"] = models
    report["synthesis"] = "llm" if models else "snippets"
    # L6: derive provenance from the citations actually rendered, so an empty
    # search (or a merely configured provider name) can never be reported.
    providers: List[str] = []
    for citation in citations:
        value = citation.get("provider")
        if isinstance(value, str) and value.strip() and value not in providers:
            providers.append(value)
    report["metadata"] = {"search_providers": providers, "provider": providers[-1] if providers else None}
    report["attachments"] = [
        {**f["attachment"], "title": section_heading(f)}
        for f in findings
        if isinstance(f, dict) and f.get("kind") == "attachment" and isinstance(f.get("attachment"), dict)
    ]
    return builder.excerpts


class _CitationBuilder:
    def __init__(self) -> None:
        self.citations: List[Dict[str, Any]] = []
        self._index: Dict[str, int] = {}
        self.excerpts: Dict[int, str] = {}

    def map_sources(self, sources: List[Any]) -> Dict[int, int]:
        mapping: Dict[int, int] = {}
        for local, source in enumerate(sources, start=1):
            if not isinstance(source, dict):
                continue
            url = source.get("url")
            key = str(url) if url else f"attachment:{source.get('title')}"
            if not url and source.get("kind") != "attachment":
                continue
            if key not in self._index:
                entry: Dict[str, Any] = {
                    "number": len(self.citations) + 1,
                    "source_id": source.get("source_id"),
                    "url": str(url) if url else None,
                    "title": source.get("title") or url,
                    "retrieved_at": source.get("retrieved_at"),
                }
                if source.get("kind") == "attachment":
                    entry["kind"] = "attachment"
                    entry["page"] = source.get("page")
                elif source.get("source_type"):
                    entry["kind"] = source["source_type"]
                    entry.update({k: source[k] for k in _CITATION_EXTRAS if source.get(k)})
                else:
                    # Plain web-search sources have no source_type, but their
                    # search provider must still be visible on the citation.
                    if source.get("provider"):
                        entry["provider"] = str(source["provider"])
                if source.get("tool") and not entry.get("tool"):
                    entry["tool"] = str(source["tool"])
                self.citations.append(entry)
                self._index[key] = len(self.citations)
            excerpt = source.get("excerpt")
            if isinstance(excerpt, str) and excerpt.strip():
                number = self._index[key]
                self.excerpts[number] = (self.excerpts.get(number, "") + "\n" + excerpt).strip()[:4000]
                self.citations[number - 1]["excerpt"] = self.excerpts[number][:1200]
                self.citations[number - 1]["quote"] = self.excerpts[number][:1200]
                self.citations[number - 1]["snippet"] = self.excerpts[number][:1200]
            mapping[local] = self._index[key]
        return mapping

    @staticmethod
    def renumber(summary: str, mapping: Dict[int, int]) -> str:
        import re

        def _sub(match: "re.Match[str]") -> str:
            mapped = [str(mapping[n]) for n in (int(x) for x in re.findall(r"\d+", match.group(0))) if n in mapping]
            return "[" + ", ".join(dict.fromkeys(mapped)) + "]" if mapped else ""

        return re.sub(_CITE, _sub, summary)


_CITATION_EXTRAS = ("tool", "provider", "authors", "year", "venue", "image_url", "license")
_KIND_LABELS = {"academic": "paper", "video": "video transcript", "social": "community discussion", "image": "image"}


def _citation_line(citation: Dict[str, Any]) -> str:
    if citation.get("kind") == "attachment":
        return f"[{citation['number']}] {citation['title']} - user attachment"
    label = _KIND_LABELS.get(str(citation.get("kind") or ""))
    details: List[str] = [label] if label else []
    if citation.get("authors"):
        details.append(str(citation["authors"]).split(",")[0] + (" et al." if "," in str(citation["authors"]) else ""))
    if citation.get("year"):
        details.append(str(citation["year"]))
    if citation.get("venue"):
        details.append(str(citation["venue"]))
    if citation.get("license"):
        details.append(str(citation["license"]))
    suffix = f" ({', '.join(details)})" if details else ""
    # Access date is rendered outside the kind/author/venue parenthesis so the
    # established citation detail string (e.g. "(paper, A. Author et al., 2022,
    # NEJM)") stays stable for downstream consumers.
    accessed = ""
    if citation.get("retrieved_at"):
        try:
            from datetime import datetime

            retrieved = datetime.fromisoformat(str(citation["retrieved_at"]).replace("Z", "+00:00"))
            accessed = f" [accessed {retrieved:%Y-%m-%d}]"
        except ValueError:
            pass
    via = f" [via {citation['provider']}]" if citation.get("provider") else ""
    return f"[{citation['number']}] {citation['title']}{suffix}{accessed}{via} - {citation['url']}"


def _attachment_line(finding: Dict[str, Any]) -> str:
    raw_info = finding.get("attachment")
    info: Dict[str, Any] = raw_info if isinstance(raw_info, dict) else {}
    label = section_heading(finding)
    bits: List[str] = []
    if info.get("page_count"):
        bits.append(f"{info['page_count']} page(s)")
    if info.get("ocr_engine"):
        bits.append(f"text read with local OCR, {info['ocr_engine']}")
    if info.get("has_text") is False:
        bits.append(str(info.get("note") or "no extractable text"))
        bits.append(f"{info.get('image_count') or 0} embedded image(s)")
    detail = f" ({'; '.join(bits)})" if bits else ""
    summary = str(finding.get("summary") or "").strip()
    show = info.get("has_text") is False or (info.get("ocr_engine") and info.get("page_count") is None)
    extra = f"\n\n{_flatten_markdown(summary)}" if show and summary else ""
    return f"- {label}{detail}{extra}"


def _flatten_markdown(text: str) -> str:
    """Keep model-written headings/rules from breaking the report outline (``### X`` -> ``**X**``)."""
    import re

    text = re.sub(r"(?m)^\s*#{1,6}\s*(.+?)\s*#*\s*$", r"**\1**", text)
    return re.sub(r"(?m)^\s*(?:-{3,}|\*{3,}|_{3,})\s*$\n?", "", text)
