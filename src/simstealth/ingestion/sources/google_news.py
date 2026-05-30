"""Google News adapter. STUBBED — requires API key.

To activate:
  1. Create a Custom Search Engine at https://cse.google.com/
  2. Enable "Search the entire web"
  3. Get a Custom Search JSON API key from https://console.cloud.google.com/
  4. Set GOOGLE_NEWS_API_KEY and GOOGLE_NEWS_CSE_ID in .env
  5. Set google_news_p1.enabled: true in config/policy.yaml
"""
from __future__ import annotations

import logging
import os

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)


class GoogleNewsAdapter(SourceAdapter):
    source_id = "google_news"
    source_name = "Google News"
    source_class = "web"

    def __init__(self) -> None:
        self._api_key = os.getenv("GOOGLE_NEWS_API_KEY", "")
        self._cse_id = os.getenv("GOOGLE_NEWS_CSE_ID", "")

    @property
    def enabled(self) -> bool:
        gate = None
        return False  # Always disabled until fully implemented

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        # STUB: not yet implemented
        logger.info("Google News adapter is stubbed — skipping")
        raise NotImplementedError(
            "GoogleNewsAdapter is not yet implemented. "
            "Set GOOGLE_NEWS_API_KEY and GOOGLE_NEWS_CSE_ID, then implement this adapter."
        )
