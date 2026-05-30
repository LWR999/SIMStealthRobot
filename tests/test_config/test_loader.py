"""Tests for YAML config loading and validation."""
from __future__ import annotations

from pathlib import Path

import pytest

from simstealth.config.loader import load_config
from simstealth.config.models import AppConfig


def test_load_config_succeeds(config: AppConfig) -> None:
    assert config.firms is not None
    assert config.themes is not None
    assert config.policy is not None
    assert config.scoring is not None
    assert config.sources is not None


def test_firms_has_t1_strategic(config: AppConfig) -> None:
    assert "T1_strategic" in config.firms.tiers
    tier = config.firms.tiers["T1_strategic"]
    assert len(tier.firms) > 0


def test_all_firms_returns_flat_list(config: AppConfig) -> None:
    all_firms = config.firms.all_firms()
    assert len(all_firms) > 0
    for tier_id, firm in all_firms:
        assert tier_id
        assert firm.name


def test_tier1_alert_firm_names(config: AppConfig) -> None:
    names = config.firms.tier1_alert_firm_names()
    assert "index ventures" in names


def test_themes_priority_order(config: AppConfig) -> None:
    themes = config.themes.themes_by_priority()
    priorities = [t.priority for t in themes]
    assert priorities == sorted(priorities)


def test_policy_recipients(config: AppConfig) -> None:
    assert len(config.policy.recipients) > 0


def test_scoring_weights_sum_to_one(config: AppConfig) -> None:
    uk_vc = config.scoring.rankers.uk_vc_deal_likelihood
    total = (
        uk_vc.firm_tier_match + uk_vc.geography_match + uk_vc.stage_proxy
        + uk_vc.stealth_signals + uk_vc.theme_relevance
    )
    assert abs(total - 1.0) < 0.01

    research = config.scoring.rankers.research_led
    total = (
        research.founder_pedigree + research.spinout_signals
        + research.patent_publication_links + research.theme_depth
        + research.commercialization_signals
    )
    assert abs(total - 1.0) < 0.01


def test_sources_has_enabled_feeds(config: AppConfig) -> None:
    feeds = config.sources.enabled_feeds()
    assert len(feeds) > 0


def test_missing_config_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nonexistent")


def test_invalid_config_raises(tmp_path: Path) -> None:
    """A firms.yaml with wrong structure should raise a clear error."""
    import shutil
    config_dir = tmp_path / "config"
    config_dir.mkdir()
    # Copy valid files except firms.yaml
    src = Path(__file__).parent.parent.parent / "config"
    for f in ["themes.yaml", "policy.yaml", "scoring.yaml", "sources.yaml"]:
        shutil.copy(src / f, config_dir / f)
    # Write invalid firms.yaml
    (config_dir / "firms.yaml").write_text("not: valid: config: at: all:\n  bad")
    with pytest.raises(ValueError, match="Invalid config in firms.yaml"):
        load_config(config_dir)
