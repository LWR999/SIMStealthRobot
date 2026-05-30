"""Research-led / founder-provenance ranker.

Scores the strength of academic origin, founder pedigree, and
research-to-commercialisation signals.
"""
from __future__ import annotations

from simstealth.config.models import AppConfig
from simstealth.entity.model import FeatureVector, StartupCandidate


class ResearchLedRanker:
    def score(self, candidate: StartupCandidate, fv: FeatureVector, config: AppConfig) -> float:
        weights = config.scoring.rankers.research_led

        score = (
            fv.effective_pedigree() * weights.founder_pedigree
            + fv.effective_spinout() * weights.spinout_signals
            + fv.patent_publication_links * weights.patent_publication_links
            + fv.theme_depth * weights.theme_depth
            + fv.commercialization_signals * weights.commercialization_signals
        )

        return max(0.0, min(1.0, score))
