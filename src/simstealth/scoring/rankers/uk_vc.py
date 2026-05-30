"""UK VC deal-likelihood ranker.

Deterministic weighted sum of features extracted from FeatureVector.
Weights are loaded from scoring.yaml at runtime.
"""
from __future__ import annotations

import re

from simstealth.config.models import AppConfig
from simstealth.entity.model import FeatureVector, StartupCandidate


class UKVCRanker:
    def score(self, candidate: StartupCandidate, fv: FeatureVector, config: AppConfig) -> float:
        weights = config.scoring.rankers.uk_vc_deal_likelihood

        components = {
            "firm_tier_match": fv.firm_tier_match,
            "geography_match": fv.geography_match,
            "stage_proxy": fv.stage_proxy,
            "stealth_signals": fv.effective_stealth(),
            "theme_relevance": fv.theme_relevance_uk_vc,
        }

        score = (
            components["firm_tier_match"] * weights.firm_tier_match
            + components["geography_match"] * weights.geography_match
            + components["stage_proxy"] * weights.stage_proxy
            + components["stealth_signals"] * weights.stealth_signals
            + components["theme_relevance"] * weights.theme_relevance
        )

        return max(0.0, min(1.0, score))
