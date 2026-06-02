"""Report builder. Assembles a ReportContext from scored startups."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from simstealth.alerting.immediate_alerts import AlertEvent
from simstealth.entity.model import (
    IntakeField,
    IntakeReadiness,
    ReportSection,
    ReportingAdvantage,
    ScoredStartup,
    RunMetadata,
)


@dataclass
class StartupCard:
    name: str
    thesis: str
    why_now: str
    firms: list[str]
    evidence_snippets: list[dict]   # [{snippet, source_name, source_url, source_class}]
    uk_vc_score: float
    research_led_score: float
    action_priority_score: float
    intake_completeness_score: float
    intake_readiness: IntakeReadiness
    reporting_advantage: ReportingAdvantage
    section: ReportSection
    intake_draft: dict[str, IntakeField]
    is_alert_eligible: bool = False
    alert_reason: str = ""
    is_same_day_3p: bool = False
    llm_used: bool = False
    reasoning_notes: str = ""


@dataclass
class ReportSection_:
    section: ReportSection
    label: str
    description: str
    cards: list[StartupCard] = field(default_factory=list)


@dataclass
class ReportContext:
    run_at: datetime
    ranking_mode: str
    total_candidates: int
    total_surfaced: int
    overlap_count: int
    alert_count: int
    sections: list[ReportSection_]
    alert_events: list[AlertEvent]
    has_alerts: bool


def build_report(
    scored: list[ScoredStartup],
    meta: RunMetadata,
    alert_events: list[AlertEvent],
) -> ReportContext:
    alert_startup_ids = {str(a.startup.candidate.id) for a in alert_events}

    overlap_cards: list[StartupCard] = []
    uk_vc_cards: list[StartupCard] = []
    research_cards: list[StartupCard] = []
    miss_cards: list[StartupCard] = []

    for ss in scored:
        card = _build_card(ss, alert_startup_ids)
        if ss.section == ReportSection.potential_miss:
            miss_cards.append(card)
        elif ss.section == ReportSection.overlap:
            overlap_cards.append(card)
        elif ss.section == ReportSection.uk_vc:
            uk_vc_cards.append(card)
        else:
            research_cards.append(card)

    sections = []
    if overlap_cards:
        sections.append(ReportSection_(
            section=ReportSection.overlap,
            label="Overlap / Highest Priority",
            description="Surfaced by both the UK VC deal-likelihood lens and the research-led lens.",
            cards=overlap_cards,
        ))
    if uk_vc_cards:
        sections.append(ReportSection_(
            section=ReportSection.uk_vc,
            label="UK VC Likely Deals",
            description="Startups likely to be in scope for tracked VC firms.",
            cards=uk_vc_cards,
        ))
    if research_cards:
        sections.append(ReportSection_(
            section=ReportSection.research_led,
            label="Global Research-Led Opportunities",
            description="Startups with strong founder-provenance, spinout, or research-commercialisation signals.",
            cards=research_cards,
        ))
    if miss_cards:
        sections.append(ReportSection_(
            section=ReportSection.potential_miss,
            label="Potential Misses",
            description="Deals by tracked firms announced this week where we had no pre-announcement signal. Review to improve coverage.",
            cards=miss_cards,
        ))

    return ReportContext(
        run_at=meta.run_at,
        ranking_mode=meta.ranking_mode,
        total_candidates=meta.total_candidates,
        total_surfaced=meta.total_surfaced,
        overlap_count=meta.overlap_count,
        alert_count=len(alert_events),
        sections=sections,
        alert_events=alert_events,
        has_alerts=bool(alert_events),
    )


def _build_card(ss: ScoredStartup, alert_ids: set[str]) -> StartupCard:
    fv = ss.feature_vector
    candidate = ss.candidate
    startup_id = str(candidate.id)

    # Evidence snippets (up to 3)
    snippets = [
        {
            "snippet": ev.snippet[:300],
            "source_name": ev.source_name,
            "source_url": ev.source_url,
            "source_class": ev.source_class.value,
        }
        for ev in candidate.evidence[:3]
    ]

    # Thesis: LLM-generated > description > first snippet fragment
    thesis = (
        fv.llm_thesis
        or candidate.description
        or (candidate.evidence[0].snippet[:120] + "…" if candidate.evidence else "")
    )

    # Why now: LLM-generated > latest evidence snippet
    why_now = fv.llm_why_now or _infer_why_now(ss)

    firms = list({m.firm_name for m in candidate.firm_matches})

    alert_event = next((a for a in [] if str(a.startup.candidate.id) == startup_id), None)

    from simstealth.entity.model import ReportingAdvantage
    return StartupCard(
        name=candidate.name,
        thesis=thesis,
        why_now=why_now,
        firms=firms,
        evidence_snippets=snippets,
        uk_vc_score=ss.uk_vc_score,
        research_led_score=ss.research_led_score,
        action_priority_score=ss.action_priority_score,
        intake_completeness_score=ss.intake_completeness_score,
        intake_readiness=ss.intake_readiness,
        reporting_advantage=ss.reporting_advantage,
        section=ss.section,
        intake_draft=ss.intake_draft,
        is_alert_eligible=startup_id in alert_ids,
        is_same_day_3p=ss.reporting_advantage == ReportingAdvantage.same_day_3p,
        llm_used=fv.llm_used,
        reasoning_notes=fv.llm_reasoning_notes,
    )


def _infer_why_now(ss: ScoredStartup) -> str:
    fv = ss.feature_vector
    candidate = ss.candidate
    reasons: list[str] = []

    if fv.is_large_seed and fv.funding_amount_usd:
        reasons.append(f"${fv.funding_amount_usd / 1_000_000:.1f}M seed raise detected")
    if candidate.has_tier1_match():
        firms = [m.firm_name for m in candidate.firm_matches if m.firm_tier.startswith("T1")]
        reasons.append(f"Tier-1 firm association: {', '.join(firms[:2])}")
    if fv.effective_spinout() > 0.5:
        reasons.append("Strong spinout / lab-origin signals")
    if fv.patent_publication_links > 0.6:
        reasons.append("Recent arXiv publication or patent filing")
    if not reasons:
        reasons.append("Newly detected across monitored sources")

    return "; ".join(reasons)
