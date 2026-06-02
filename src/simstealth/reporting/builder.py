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
    StartupCandidate,
    RunMetadata,
)
from simstealth.papers.model import ScoredPaper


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
    card_type: str = "company"      # "company" or "founder"
    founder_name: str = ""          # populated for founder cards
    signal_sources: list[str] = field(default_factory=list)  # e.g. ["Companies House (pre_3p)"]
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
    papers: list[ScoredPaper] = field(default_factory=list)
    reviewed: list[dict] = field(default_factory=list)
    watched_firms: list[str] = field(default_factory=list)
    show_intake_draft: bool = False


def build_report(
    scored: list[ScoredStartup],
    meta: RunMetadata,
    alert_events: list[AlertEvent],
    papers: list[ScoredPaper] | None = None,
    all_candidates: list[StartupCandidate] | None = None,
    watched_firms: list[str] | None = None,
    show_intake_draft: bool = False,
) -> ReportContext:
    alert_startup_ids = {str(a.startup.candidate.id) for a in alert_events}

    company_cards: list[StartupCard] = []
    founder_cards: list[StartupCard] = []
    miss_cards: list[StartupCard] = []

    for ss in scored:
        card = _build_card(ss, alert_startup_ids)
        if ss.section == ReportSection.potential_miss:
            miss_cards.append(card)
        elif card.card_type == "founder":
            founder_cards.append(card)
        else:
            company_cards.append(card)

    sections = []
    if company_cards:
        sections.append(ReportSection_(
            section=ReportSection.uk_vc,
            label="Companies to Watch",
            description="Newly incorporated or early-coverage companies found via pre-announcement sources before any public funding announcement.",
            cards=company_cards,
        ))
    if founder_cards:
        sections.append(ReportSection_(
            section=ReportSection.research_led,
            label="Founders to Watch",
            description="Researchers and founders detected via LinkedIn stealth profiles and academic paper affiliations — likely pre-company or very early stage.",
            cards=founder_cards,
        ))
    if miss_cards:
        sections.append(ReportSection_(
            section=ReportSection.potential_miss,
            label="Potential Stealth Misses",
            description="Deals by tracked firms announced this week where we had no pre-announcement signal. Review to understand coverage gaps.",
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
        papers=papers or [],
        reviewed=_build_reviewed(all_candidates or []),
        watched_firms=watched_firms or [],
        show_intake_draft=show_intake_draft,
    )


def _build_reviewed(candidates: list[StartupCandidate]) -> list[dict]:
    """Build compact summary rows for all reviewed candidates."""
    rows = []
    for c in candidates:
        if not c.evidence:
            continue
        primary_ev = c.evidence[0]

        # Segment label based on primary evidence source
        src_class = primary_ev.source_class.value
        if src_class == "registry":
            segment = "New UK Co"
        elif src_class == "publication":
            segment = "Research"
        elif src_class == "grant":
            segment = "Grant"
        elif src_class == "web":
            segment = "Founder Signal"
        elif src_class == "portfolio":
            segment = "Portfolio"
        else:
            segment = "News"

        # Best one-liner description
        snippet = primary_ev.snippet
        # Strip boilerplate CH prefix
        if "is an active" in snippet and "SIC:" in snippet:
            desc = snippet.split(". SIC:")[0].strip()
            desc = desc.split("incorporated ")[0].strip().rstrip(",")
        else:
            desc = snippet[:100].replace("\n", " ").strip()
            if len(snippet) > 100:
                desc += "…"

        rows.append({
            "name": c.name,
            "segment": segment,
            "source": primary_ev.source_name,
            "desc": desc,
            "adv": primary_ev.reporting_advantage.value,
        })

    # Sort: pre_3p first, then by name
    adv_order = {"pre_3p": 0, "same_day_3p": 1, "post_3p": 2}
    rows.sort(key=lambda r: (adv_order.get(r["adv"], 3), r["name"]))
    return rows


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

    # Deduplicated source labels e.g. "Companies House (pre_3p)"
    seen_sources: set[str] = set()
    signal_sources: list[str] = []
    for ev in candidate.evidence:
        adv_label = {"pre_3p": "pre-3P", "same_day_3p": "same-day", "post_3p": "post-3P"}.get(
            ev.reporting_advantage.value, ev.reporting_advantage.value
        )
        label = f"{ev.source_name} ({adv_label})"
        if label not in seen_sources:
            seen_sources.add(label)
            signal_sources.append(label)

    alert_event = next((a for a in [] if str(a.startup.candidate.id) == startup_id), None)

    from simstealth.entity.model import ReportingAdvantage, SourceClass
    # Founder signal: LinkedIn profiles and academic paper affiliations
    primary_ev = candidate.evidence[0] if candidate.evidence else None
    primary_src = primary_ev.source_class if primary_ev else None
    card_type = "founder" if primary_src in (SourceClass.publication, SourceClass.web) else "company"

    # Extract founder name: LinkedIn raw_metadata, or first paper author
    founder_name = ""
    for ev in candidate.evidence:
        fn = ev.raw_metadata.get("founder_name", "")
        if fn:
            founder_name = fn
            break
    if not founder_name and primary_src == SourceClass.publication:
        # arXiv/S2: use first author from the snippet if we can parse it
        # Stored in raw_metadata for S2, or infer from snippet
        for ev in candidate.evidence:
            authors = ev.raw_metadata.get("authors", [])
            if authors:
                founder_name = authors[0] if isinstance(authors, list) else str(authors)
                break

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
        card_type=card_type,
        founder_name=founder_name,
        signal_sources=signal_sources,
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

    # For Companies House-only candidates: surface the specific CH facts
    if not reasons:
        for ev in candidate.evidence:
            if ev.source_class.value == "registry":
                meta = ev.raw_metadata
                created = meta.get("date_of_creation", "")
                location = meta.get("location", "")
                sics = ", ".join(meta.get("sic_codes") or [])
                parts = []
                if created:
                    parts.append(f"Incorporated {created}")
                if location:
                    parts.append(f"based in {location}")
                if sics:
                    parts.append(f"SIC {sics}")
                if parts:
                    reasons.append(" · ".join(parts))
                break

    if not reasons:
        reasons.append("First seen in monitored sources")

    return "; ".join(reasons)
