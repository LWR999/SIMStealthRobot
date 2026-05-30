"""Integration tests for the scoring engine using mock fixture data."""
from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import patch

import pytest

from simstealth.config.models import AppConfig
from simstealth.entity.model import ReportSection, SourceClass
from simstealth.ingestion.pipeline import run_ingestion
from simstealth.scoring.engine import ScoringEngine
from tests.conftest import make_candidate, make_evidence


@pytest.fixture
def demo_config(config: AppConfig) -> AppConfig:
    """Config with demo_mode enabled."""
    config.policy.demo_mode = True
    return config


@pytest.mark.asyncio
async def test_full_pipeline_with_mock_data(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    assert len(candidates) > 0


@pytest.mark.asyncio
async def test_scoring_produces_results(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    # Disable LLM for test
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)
    assert len(scored) > 0


@pytest.mark.asyncio
async def test_overlap_detected(demo_config: AppConfig) -> None:
    """NeuralFab should appear in overlap section (matches both populations)."""
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    overlap = [s for s in scored if s.section == ReportSection.overlap]
    assert len(overlap) >= 1


@pytest.mark.asyncio
async def test_scores_are_bounded(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    for s in scored:
        assert 0.0 <= s.uk_vc_score <= 1.0
        assert 0.0 <= s.research_led_score <= 1.0
        assert 0.0 <= s.action_priority_score <= 1.0
        assert 0.0 <= s.intake_completeness_score <= 1.0


@pytest.mark.asyncio
async def test_max_items_cap_respected(demo_config: AppConfig) -> None:
    demo_config.policy.report.max_items = 2
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)
    assert len(scored) <= 2


def test_feature_extraction_uk_geography(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    candidate = make_candidate(location="London, UK")
    engine._extract_firm_matches(candidate)
    fv = engine._extract_features(candidate)
    assert fv.geography_match == 1.0


def test_feature_extraction_us_geography(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    candidate = make_candidate(location="San Francisco, CA, US")
    fv = engine._extract_features(candidate)
    assert fv.geography_match == 0.5


def test_feature_extraction_funding_detected(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    candidate = make_candidate(
        snippets=["The company raised $8M seed round led by Index Ventures."]
    )
    fv = engine._extract_features(candidate)
    assert fv.funding_amount_usd == 8_000_000
    assert fv.is_large_seed is True


def test_large_seed_threshold_respected(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    small_candidate = make_candidate(snippets=["Company raised $2M seed."])
    large_candidate = make_candidate(snippets=["Company raised $10M seed."])
    fv_small = engine._extract_features(small_candidate)
    fv_large = engine._extract_features(large_candidate)
    assert fv_small.is_large_seed is False
    assert fv_large.is_large_seed is True


def test_firm_match_detected(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    candidate = make_candidate(
        snippets=["The round was led by Index Ventures, with participation from Atomico."]
    )
    matches = engine._extract_firm_matches(candidate)
    firm_names = [m.firm_name for m in matches]
    assert "Index Ventures" in firm_names
    assert "Atomico" in firm_names


def test_spinout_signals_detected(config: AppConfig) -> None:
    engine = ScoringEngine(config)
    candidate = make_candidate(
        snippets=["A spinout from Cambridge University Technology Transfer Office (TTO). "
                  "Founders hold PhDs in machine learning."]
    )
    fv = engine._extract_features(candidate)
    assert fv.spinout_signals > 0.0
    assert fv.founder_pedigree > 0.0
