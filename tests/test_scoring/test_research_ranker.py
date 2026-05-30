"""Tests for the research-led ranker."""
from __future__ import annotations

import pytest

from simstealth.config.models import AppConfig
from simstealth.entity.model import FeatureVector, SourceClass
from simstealth.scoring.rankers.research_led import ResearchLedRanker
from tests.conftest import make_candidate, make_evidence


@pytest.fixture
def ranker() -> ResearchLedRanker:
    return ResearchLedRanker()


def test_zero_features_scores_zero(ranker: ResearchLedRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv = FeatureVector()
    assert ranker.score(candidate, fv, config) == 0.0


def test_strong_spinout_signals_score_high(ranker: ResearchLedRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv = FeatureVector(
        founder_pedigree=0.9,
        spinout_signals=0.9,
        patent_publication_links=0.8,
        theme_depth=0.7,
        commercialization_signals=0.5,
    )
    score = ranker.score(candidate, fv, config)
    assert score > 0.75


def test_llm_spinout_overrides_rule_based(ranker: ResearchLedRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv_llm = FeatureVector(spinout_signals=0.1, llm_spinout_signal=0.95)
    fv_rule = FeatureVector(spinout_signals=0.1)
    assert ranker.score(candidate, fv_llm, config) > ranker.score(candidate, fv_rule, config)


def test_score_bounded(ranker: ResearchLedRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv = FeatureVector(
        founder_pedigree=1.0,
        spinout_signals=1.0,
        patent_publication_links=1.0,
        theme_depth=1.0,
        commercialization_signals=1.0,
    )
    score = ranker.score(candidate, fv, config)
    assert 0.0 <= score <= 1.0
