"""Core in-memory data model. No database imports here."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from uuid import UUID, uuid4


class SourceClass(str, Enum):
    registry = "registry"
    web = "web"
    publication = "publication"
    patent = "patent"
    grant = "grant"
    newsletter = "newsletter"
    portfolio = "portfolio"
    other = "other"


class SourceVisibility(str, Enum):
    private = "private"
    obscure_public = "obscure_public"
    mainstream_public = "mainstream_public"


class Major3PPresence(str, Enum):
    none = "none"
    same_day = "same_day"
    already_listed = "already_listed"


class ReportingAdvantage(str, Enum):
    pre_3p = "pre_3p"
    same_day_3p = "same_day_3p"
    post_3p = "post_3p"


class IntakeReadiness(str, Enum):
    watch_only = "watch_only"
    report_ready = "report_ready"
    intake_ready = "intake_ready"


class ReportSection(str, Enum):
    overlap = "overlap"
    uk_vc = "uk_vc"
    research_led = "research_led"
    potential_miss = "potential_miss"


class IntakeFieldStatus(str, Enum):
    confirmed = "confirmed"
    inferred = "inferred"
    missing = "missing"
    needs_human_judgment = "needs_human_judgment"


@dataclass
class IntakeField:
    value: str | None
    status: IntakeFieldStatus

    def __str__(self) -> str:
        return self.value or ""


@dataclass
class RawSignal:
    """Output of a single source adapter fetch."""
    startup_name: str
    snippet: str
    source_url: str
    source_class: SourceClass
    source_name: str
    observed_at: datetime
    source_visibility: SourceVisibility = SourceVisibility.obscure_public
    major_3p_presence: Major3PPresence = Major3PPresence.none
    reporting_advantage: ReportingAdvantage = ReportingAdvantage.pre_3p
    raw_metadata: dict = field(default_factory=dict)


@dataclass
class FirmMatch:
    firm_name: str
    firm_tier: str
    match_confidence: float
    match_basis: str


@dataclass
class EvidenceItem:
    id: UUID
    startup_id: UUID
    snippet: str
    source_url: str
    source_class: SourceClass
    source_name: str
    observed_at: datetime
    source_visibility: SourceVisibility
    major_3p_presence: Major3PPresence
    reporting_advantage: ReportingAdvantage
    raw_metadata: dict = field(default_factory=dict)


@dataclass
class StartupCandidate:
    """Merged entity with all evidence from all sources."""
    id: UUID
    name: str
    canonical_name: str
    aliases: list[str]
    evidence: list[EvidenceItem]
    firm_matches: list[FirmMatch] = field(default_factory=list)
    location: str | None = None
    founded_year: int | None = None
    vertical: str | None = None
    description: str | None = None
    website: str | None = None

    def all_text(self) -> str:
        """Concatenated snippets for keyword scanning."""
        return " ".join(e.snippet for e in self.evidence).lower()

    def has_tier1_match(self) -> bool:
        return any(m.firm_tier.startswith("T1") for m in self.firm_matches)

    def best_firm_match(self) -> FirmMatch | None:
        if not self.firm_matches:
            return None
        return max(self.firm_matches, key=lambda m: m.match_confidence)


@dataclass
class FeatureVector:
    """Deterministic + LLM-enriched features for a candidate."""
    # UK VC features
    firm_tier_match: float = 0.0
    matched_firm_tier: str | None = None
    matched_firm_names: list[str] = field(default_factory=list)
    geography_match: float = 0.0
    stage_proxy: float = 0.0
    stealth_signals: float = 0.0
    theme_relevance_uk_vc: float = 0.0

    # Research-led features
    founder_pedigree: float = 0.0
    spinout_signals: float = 0.0
    patent_publication_links: float = 0.0
    theme_depth: float = 0.0
    commercialization_signals: float = 0.0

    # Action / alert
    funding_amount_usd: float | None = None
    is_large_seed: bool = False

    # LLM-derived (None means LLM was not run or did not fire for this feature)
    llm_spinout_signal: float | None = None
    llm_founder_pedigree_signal: float | None = None
    llm_stealth_signal: float | None = None
    llm_reasoning_notes: str = ""
    llm_inferred_vertical: str | None = None
    llm_inferred_founder_type: str | None = None
    llm_inferred_stage: str | None = None
    llm_inferred_location: str | None = None
    llm_why_now: str | None = None
    llm_thesis: str | None = None
    llm_used: bool = False

    def effective_spinout(self) -> float:
        return self.llm_spinout_signal if self.llm_spinout_signal is not None else self.spinout_signals

    def effective_pedigree(self) -> float:
        return self.llm_founder_pedigree_signal if self.llm_founder_pedigree_signal is not None else self.founder_pedigree

    def effective_stealth(self) -> float:
        return self.llm_stealth_signal if self.llm_stealth_signal is not None else self.stealth_signals


@dataclass
class ScoredStartup:
    """Fully scored candidate ready for reporting."""
    candidate: StartupCandidate
    feature_vector: FeatureVector
    uk_vc_score: float
    research_led_score: float
    action_priority_score: float
    intake_completeness_score: float
    intake_readiness: IntakeReadiness
    reporting_advantage: ReportingAdvantage
    section: ReportSection
    intake_draft: dict[str, IntakeField] = field(default_factory=dict)


@dataclass
class RunMetadata:
    id: UUID
    run_at: datetime
    ranking_mode: str
    total_candidates: int
    total_surfaced: int
    overlap_count: int
    alert_count: int = 0
