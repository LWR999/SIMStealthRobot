"""Shared pytest fixtures."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import pytest

from simstealth.config.loader import load_config
from simstealth.config.models import AppConfig
from simstealth.entity.model import (
    EvidenceItem,
    FeatureVector,
    FirmMatch,
    Major3PPresence,
    ReportingAdvantage,
    SourceClass,
    SourceVisibility,
    StartupCandidate,
)

_CONFIG_DIR = Path(__file__).parent.parent / "config"
_FIXTURES_DIR = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def config() -> AppConfig:
    return load_config(_CONFIG_DIR)


@pytest.fixture
def now() -> datetime:
    return datetime(2026, 5, 30, 10, 0, 0, tzinfo=timezone.utc)


def make_evidence(
    snippet: str,
    source_class: SourceClass = SourceClass.registry,
    source_name: str = "Test Source",
    source_url: str = "https://example.com",
    startup_id=None,
    reporting_advantage: ReportingAdvantage = ReportingAdvantage.pre_3p,
    raw_metadata: dict | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        id=uuid4(),
        startup_id=startup_id or uuid4(),
        snippet=snippet,
        source_url=source_url,
        source_class=source_class,
        source_name=source_name,
        observed_at=datetime.now(timezone.utc),
        source_visibility=SourceVisibility.obscure_public,
        major_3p_presence=Major3PPresence.none,
        reporting_advantage=reporting_advantage,
        raw_metadata=raw_metadata or {},
    )


def make_candidate(
    name: str = "Test Startup Ltd",
    location: str = "London, UK",
    snippets: list[str] | None = None,
    firm_matches: list[FirmMatch] | None = None,
    description: str | None = None,
) -> StartupCandidate:
    startup_id = uuid4()
    if snippets is None:
        snippets = ["Test startup operating in the AI/ML space."]
    evidence = [make_evidence(s, startup_id=startup_id) for s in snippets]
    return StartupCandidate(
        id=startup_id,
        name=name,
        canonical_name=name.lower(),
        aliases=[],
        evidence=evidence,
        firm_matches=firm_matches or [],
        location=location,
        description=description,
    )
