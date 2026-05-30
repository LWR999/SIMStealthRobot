"""Action priority ranker.

Composite score that rewards overlap, visibility advantage, tier-1 association,
and large-seed criteria. This is the primary sort key for the report.
"""
from __future__ import annotations

from simstealth.config.models import AppConfig
from simstealth.entity.model import FeatureVector, ReportingAdvantage, StartupCandidate


class ActionPriorityRanker:
    def score(
        self,
        candidate: StartupCandidate,
        fv: FeatureVector,
        uk_vc_score: float,
        research_led_score: float,
        inclusion_threshold: float,
        config: AppConfig,
    ) -> float:
        w = config.scoring.rankers.action_priority
        vis_scores = config.scoring.visibility_advantage_scores

        # Overlap bonus: both populations score above the inclusion threshold
        is_overlap = uk_vc_score >= inclusion_threshold and research_led_score >= inclusion_threshold
        overlap = w.overlap_bonus if is_overlap else 0.0

        # Intake readiness contribution: computed downstream, use intake completeness proxy
        # (full intake score not available here; action priority uses a lightweight proxy)
        intake_proxy = (uk_vc_score + research_led_score) / 2.0
        intake_contribution = intake_proxy * w.intake_readiness_weight

        # Visibility advantage
        best_advantage = _best_reporting_advantage(candidate)
        vis_value = getattr(vis_scores, best_advantage.value, 0.1)
        visibility = vis_value * w.visibility_advantage

        # Tier-1 association
        tier1 = w.tier1_association_bonus if candidate.has_tier1_match() else 0.0

        # Large seed
        large_seed = w.large_seed_bonus if fv.is_large_seed else 0.0

        score = overlap + intake_contribution + visibility + tier1 + large_seed
        return max(0.0, min(1.0, score))


def _best_reporting_advantage(candidate: StartupCandidate) -> ReportingAdvantage:
    advantages = [e.reporting_advantage for e in candidate.evidence]
    if ReportingAdvantage.pre_3p in advantages:
        return ReportingAdvantage.pre_3p
    if ReportingAdvantage.same_day_3p in advantages:
        return ReportingAdvantage.same_day_3p
    return ReportingAdvantage.post_3p
