"""Semantic Scholar adapter. STUBBED — optional API key for higher rate limits.

Semantic Scholar API is free at low volume. This adapter is stubbed pending
prioritisation — arXiv covers the most important publication signals in v1.

To implement:
  1. Register at https://www.semanticscholar.org/product/api
  2. Set SEMANTIC_SCHOLAR_API_KEY in .env (optional; unauthenticated has lower limits)
  3. Implement _search_papers() using the /graph/v1/paper/search endpoint
"""
from __future__ import annotations

import logging

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)


class SemanticScholarAdapter(SourceAdapter):
    source_id = "semantic_scholar"
    source_name = "Semantic Scholar"
    source_class = "publication"

    @property
    def enabled(self) -> bool:
        return False  # Stubbed

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        logger.info("Semantic Scholar adapter is stubbed — skipping")
        return []
