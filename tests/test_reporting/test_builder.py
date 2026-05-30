"""Tests for report builder."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from unittest.mock import patch
from uuid import uuid4

import pytest

from simstealth.config.models import AppConfig
from simstealth.entity.model import RunMetadata
from simstealth.ingestion.pipeline import run_ingestion
from simstealth.reporting.builder import build_report
from simstealth.scoring.engine import ScoringEngine


@pytest.fixture
def demo_config(config: AppConfig) -> AppConfig:
    config.policy.demo_mode = True
    return config


@pytest.mark.asyncio
async def test_build_report_produces_sections(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(),
        run_at=datetime.now(timezone.utc),
        ranking_mode="balanced",
        total_candidates=len(candidates),
        total_surfaced=len(scored),
        overlap_count=sum(1 for s in scored if s.section.value == "overlap"),
    )
    context = build_report(scored, meta, [])
    assert len(context.sections) > 0


@pytest.mark.asyncio
async def test_cards_have_required_fields(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(),
        run_at=datetime.now(timezone.utc),
        ranking_mode="balanced",
        total_candidates=len(candidates),
        total_surfaced=len(scored),
        overlap_count=0,
    )
    context = build_report(scored, meta, [])

    for section in context.sections:
        for card in section.cards:
            assert card.name
            assert card.thesis
            assert card.why_now
            assert card.intake_draft
            assert "startup_name" in card.intake_draft
            assert "amazon_alias" in card.intake_draft


@pytest.mark.asyncio
async def test_intake_draft_amazon_alias(demo_config: AppConfig) -> None:
    candidates, *_ = await run_ingestion(demo_config)
    with patch.dict("os.environ", {}, clear=False):
        import os
        os.environ.pop("ANTHROPIC_API_KEY", None)
        engine = ScoringEngine(demo_config)
        scored = engine.score(candidates)

    meta = RunMetadata(
        id=uuid4(), run_at=datetime.now(timezone.utc),
        ranking_mode="balanced", total_candidates=1, total_surfaced=1, overlap_count=0,
    )
    context = build_report(scored, meta, [])

    for section in context.sections:
        for card in section.cards:
            alias_field = card.intake_draft.get("amazon_alias")
            assert alias_field is not None
            assert alias_field.value == demo_config.policy.intake.amazon_alias
