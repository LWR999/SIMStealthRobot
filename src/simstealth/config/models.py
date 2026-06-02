"""Pydantic v2 models for all five YAML config files."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, model_validator


# ── firms.yaml ────────────────────────────────────────────────────────────────

class Firm(BaseModel):
    name: str
    aliases: list[str] = []
    focus: list[str] = []
    geographies: list[str] = []
    portfolio_url: str = ""
    notes: str = ""


class FirmTier(BaseModel):
    label: str
    alert_on_association: bool = False
    firms: list[Firm] = []


class FirmsConfig(BaseModel):
    version: str
    tiers: dict[str, FirmTier]

    def all_firms(self) -> list[tuple[str, Firm]]:
        """Returns (tier_id, firm) for every firm across all tiers."""
        return [(tier_id, firm) for tier_id, tier in self.tiers.items() for firm in tier.firms]

    def tier1_alert_firm_names(self) -> set[str]:
        names: set[str] = set()
        for tier_id, tier in self.tiers.items():
            if tier.alert_on_association:
                for firm in tier.firms:
                    names.add(firm.name.lower())
                    names.update(a.lower() for a in firm.aliases)
        return names


# ── themes.yaml ───────────────────────────────────────────────────────────────

class Subtheme(BaseModel):
    id: str
    label: str


class Theme(BaseModel):
    id: str
    label: str
    priority: int
    keywords: list[str] = []
    subthemes: list[Subtheme | str] = []
    notes: str = ""


class GeographyPreferences(BaseModel):
    primary: list[str] = []
    secondary: list[str] = []
    expand_on_firm_investment: bool = True
    note: str = ""


class ThemesConfig(BaseModel):
    version: str
    themes: list[Theme]
    geography_preferences: GeographyPreferences

    def themes_by_priority(self) -> list[Theme]:
        return sorted(self.themes, key=lambda t: t.priority)

    def all_keywords(self) -> list[str]:
        return [kw for theme in self.themes for kw in theme.keywords]


# ── policy.yaml ───────────────────────────────────────────────────────────────

class ScheduleConfig(BaseModel):
    cron: str = "0 10 * * *"
    timezone: str = "Europe/London"
    enabled: bool = True


class RecipientConfig(BaseModel):
    email: str
    name: str = ""


class ReportConfig(BaseModel):
    max_items: int = 20
    ranking_mode: Literal["precision", "balanced", "recall"] = "balanced"


class VisibilityGate(BaseModel):
    id: str
    label: str
    enabled: bool = False


class VisibilityConfig(BaseModel):
    major_3p_gates: list[VisibilityGate] = []
    same_day_policy: Literal["eligible_urgent", "exclude"] = "eligible_urgent"

    def enabled_gate_ids(self) -> list[str]:
        return [g.id for g in self.major_3p_gates if g.enabled]


class AlertsConfig(BaseModel):
    large_seed_threshold_usd: int = 5_000_000
    tier1_firm_alert: bool = True
    send_immediately: bool = True
    min_action_priority_score: float = 0.65
    max_alerts_per_run: int = 5


class IntakeReadinessThresholds(BaseModel):
    watch_only: float = 0.30
    report_ready: float = 0.60
    intake_ready: float = 0.85


class IntakeConfig(BaseModel):
    amazon_alias: str = ""
    show_intake_draft: bool = True
    readiness_thresholds: IntakeReadinessThresholds = Field(
        default_factory=IntakeReadinessThresholds
    )


class PolicyConfig(BaseModel):
    version: str
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    recipients: list[RecipientConfig] = []
    report: ReportConfig = Field(default_factory=ReportConfig)
    visibility: VisibilityConfig = Field(default_factory=VisibilityConfig)
    alerts: AlertsConfig = Field(default_factory=AlertsConfig)
    intake: IntakeConfig = Field(default_factory=IntakeConfig)
    signal_lookback_days: int = 7
    ch_lookback_days: int = 30
    papers_lookback_days: int = 180
    demo_mode: bool = False


# ── scoring.yaml ──────────────────────────────────────────────────────────────

class UKVCFeatures(BaseModel):
    firm_tier_match: float = 0.30
    geography_match: float = 0.15
    stage_proxy: float = 0.15
    stealth_signals: float = 0.20
    theme_relevance: float = 0.20

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> "UKVCFeatures":
        total = self.firm_tier_match + self.geography_match + self.stage_proxy + self.stealth_signals + self.theme_relevance
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"uk_vc_deal_likelihood feature weights must sum to 1.0, got {total:.3f}")
        return self


class ResearchLedFeatures(BaseModel):
    founder_pedigree: float = 0.25
    spinout_signals: float = 0.25
    patent_publication_links: float = 0.20
    theme_depth: float = 0.20
    commercialization_signals: float = 0.10

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> "ResearchLedFeatures":
        total = (self.founder_pedigree + self.spinout_signals + self.patent_publication_links
                 + self.theme_depth + self.commercialization_signals)
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"research_led feature weights must sum to 1.0, got {total:.3f}")
        return self


class ActionPriorityComponents(BaseModel):
    overlap_bonus: float = 0.20
    intake_readiness_weight: float = 0.15
    visibility_advantage: float = 0.30
    tier1_association_bonus: float = 0.20
    large_seed_bonus: float = 0.15

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> "ActionPriorityComponents":
        total = (self.overlap_bonus + self.intake_readiness_weight + self.visibility_advantage
                 + self.tier1_association_bonus + self.large_seed_bonus)
        if abs(total - 1.0) > 0.01:
            raise ValueError(f"action_priority component weights must sum to 1.0, got {total:.3f}")
        return self


class IntakeCompletenessConfig(BaseModel):
    required_fields: list[str] = []
    optional_fields: list[str] = []
    confirmed_weight: float = 1.0
    inferred_weight: float = 0.5


class RankersConfig(BaseModel):
    uk_vc_deal_likelihood: UKVCFeatures = Field(default_factory=UKVCFeatures)
    research_led: ResearchLedFeatures = Field(default_factory=ResearchLedFeatures)
    action_priority: ActionPriorityComponents = Field(default_factory=ActionPriorityComponents)
    intake_completeness: IntakeCompletenessConfig = Field(default_factory=IntakeCompletenessConfig)


class ModeConfig(BaseModel):
    inclusion_threshold: float
    max_items_override: int | None = None


class VisibilityAdvantageScores(BaseModel):
    pre_3p: float = 1.0
    same_day_3p: float = 0.5
    post_3p: float = 0.1


class ScoringConfig(BaseModel):
    version: str
    rankers: RankersConfig = Field(default_factory=RankersConfig)
    modes: dict[str, ModeConfig] = Field(default_factory=dict)
    visibility_advantage_scores: VisibilityAdvantageScores = Field(
        default_factory=VisibilityAdvantageScores
    )


# ── sources.yaml ──────────────────────────────────────────────────────────────

class FeedSource(BaseModel):
    id: str
    url: str
    label: str
    source_class: str
    signal_types: list[str] = []
    enabled: bool = True
    notes: str = ""
    firm_name: str = ""  # populated for vc_blog feeds; used to attach firm match to signals


class VCBlogSource(BaseModel):
    id: str
    url: str
    label: str
    firm_name: str
    source_class: str = "portfolio"
    enabled: bool = True


class SourcesConfig(BaseModel):
    version: str
    rss_feeds: list[FeedSource] = []
    vc_blogs: list[VCBlogSource] = []

    def enabled_feeds(self) -> list[FeedSource]:
        return [f for f in self.rss_feeds if f.enabled]

    def enabled_vc_blogs(self) -> list[VCBlogSource]:
        return [b for b in self.vc_blogs if b.enabled]


# ── Composite AppConfig ───────────────────────────────────────────────────────

@dataclass
class AppConfig:
    firms: FirmsConfig
    themes: ThemesConfig
    policy: PolicyConfig
    scoring: ScoringConfig
    sources: SourcesConfig
