"""Source adapter registry. Maps source IDs to adapter instances."""
from __future__ import annotations

import logging

from simstealth.config.models import AppConfig
from simstealth.ingestion.base import SourceAdapter
from simstealth.ingestion.mock.mock_source import MockSourceAdapter
from simstealth.ingestion.sources.arxiv import ArxivAdapter
from simstealth.ingestion.sources.beauhurst import BeauhurstAdapter
from simstealth.ingestion.sources.companies_house import CompaniesHouseAdapter
from simstealth.ingestion.sources.crunchbase import CrunchbaseAdapter
from simstealth.ingestion.sources.google_news import GoogleNewsAdapter
from simstealth.ingestion.sources.linkedin_google import LinkedInGoogleAdapter
from simstealth.ingestion.sources.pitchbook import PitchBookAdapter
from simstealth.ingestion.sources.rss_feeds import RSSFeedAdapter
from simstealth.ingestion.sources.semantic_scholar import SemanticScholarAdapter
from simstealth.ingestion.sources.vc_portfolio import VCPortfolioAdapter

logger = logging.getLogger(__name__)


def build_registry(config: AppConfig) -> list[SourceAdapter]:
    """Return the list of adapters to run for this pipeline execution.

    In demo_mode, only the mock adapter is returned.
    Otherwise, all adapters with enabled=True are included.
    """
    if config.policy.demo_mode:
        logger.info("Demo mode: using mock source adapter only")
        return [MockSourceAdapter()]

    all_adapters: list[SourceAdapter] = [
        CompaniesHouseAdapter(),
        ArxivAdapter(),
        RSSFeedAdapter(),
        VCPortfolioAdapter(),
        GoogleNewsAdapter(),
        LinkedInGoogleAdapter(),
        SemanticScholarAdapter(),
        PitchBookAdapter(),
        CrunchbaseAdapter(),
        BeauhurstAdapter(),
    ]

    enabled = [a for a in all_adapters if a.enabled]
    disabled = [a for a in all_adapters if not a.enabled]

    if disabled:
        logger.debug(
            "Disabled adapters: %s",
            ", ".join(f"{a.source_id}{'(placeholder)' if a.is_placeholder else ''}" for a in disabled),
        )

    logger.info("Active adapters: %s", ", ".join(a.source_id for a in enabled))
    return enabled
