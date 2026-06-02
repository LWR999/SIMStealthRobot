"""Tests for HTML renderer."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest

from simstealth.config.models import AppConfig
from simstealth.entity.model import RunMetadata
from simstealth.ingestion.pipeline import run_ingestion
from simstealth.reporting.builder import build_report
from simstealth.reporting.renderer import render_report
from simstealth.scoring.engine import ScoringEngine


@pytest.fixture
def demo_config(config: AppConfig) -> AppConfig:
    config.policy.demo_mode = True
    return config


@pytest.mark.asyncio
async def test_render_produces_html(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(), run_at=datetime.now(timezone.utc),
        ranking_mode="balanced", total_candidates=len(candidates),
        total_surfaced=len(scored), overlap_count=0,
    )
    context = build_report(scored, meta, [])
    html = render_report(context)

    assert "<!DOCTYPE html>" in html
    assert "Stealth Detection Report" in html
    assert len(html) > 1000


@pytest.mark.asyncio
async def test_render_contains_startup_names(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(), run_at=datetime.now(timezone.utc),
        ranking_mode="balanced", total_candidates=len(candidates),
        total_surfaced=len(scored), overlap_count=0,
    )
    context = build_report(scored, meta, [])
    html = render_report(context)

    surfaced_names = [s.candidate.name for s in scored]
    for name in surfaced_names:
        assert name in html, f"Expected {name} to appear in rendered HTML"


@pytest.mark.asyncio
async def test_render_contains_intake_draft(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(), run_at=datetime.now(timezone.utc),
        ranking_mode="balanced", total_candidates=len(candidates),
        total_surfaced=len(scored), overlap_count=0,
    )
    context = build_report(scored, meta, [], show_intake_draft=True)
    html = render_report(context)

    assert "AWS Intake Draft" in html
    assert demo_config.policy.intake.amazon_alias in html
