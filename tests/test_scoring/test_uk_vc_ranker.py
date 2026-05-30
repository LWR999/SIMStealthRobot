"""Tests for the UK VC deal-likelihood ranker."""
from __future__ import annotations

import pytest

from simstealth.config.models import AppConfig
from simstealth.entity.model import FeatureVector, FirmMatch
from simstealth.scoring.rankers.uk_vc import UKVCRanker
from tests.conftest import make_candidate


@pytest.fixture
def ranker() -> UKVCRanker:
    return UKVCRanker()


def test_zero_features_scores_zero(ranker: UKVCRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv = FeatureVector()
    score = ranker.score(candidate, fv, config)
    assert score == 0.0


def test_perfect_features_scores_one(ranker: UKVCRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv = FeatureVector(
        firm_tier_match=1.0,
        geography_match=1.0,
        stage_proxy=1.0,
        stealth_signals=1.0,
        theme_relevance_uk_vc=1.0,
    )
    score = ranker.score(candidate, fv, config)
    assert abs(score - 1.0) < 0.01


def test_score_bounded_between_zero_and_one(ranker: UKVCRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    for firm_tier in [0.0, 0.5, 1.0]:
        for geo in [0.0, 0.5, 1.0]:
            fv = FeatureVector(firm_tier_match=firm_tier, geography_match=geo)
            score = ranker.score(candidate, fv, config)
            assert 0.0 <= score <= 1.0


def test_tier1_match_has_highest_contribution(ranker: UKVCRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv_tier1 = FeatureVector(firm_tier_match=1.0)
    fv_tier2 = FeatureVector(firm_tier_match=0.5)
    assert ranker.score(candidate, fv_tier1, config) > ranker.score(candidate, fv_tier2, config)


def test_llm_stealth_signal_used_when_available(ranker: UKVCRanker, config: AppConfig) -> None:
    candidate = make_candidate()
    fv_with_llm = FeatureVector(stealth_signals=0.0, llm_stealth_signal=0.9)
    fv_without_llm = FeatureVector(stealth_signals=0.0)
    score_with = ranker.score(candidate, fv_with_llm, config)
    score_without = ranker.score(candidate, fv_without_llm, config)
    assert score_with > score_without
