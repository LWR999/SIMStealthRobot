"""Crunchbase adapter. PLACEHOLDER — subscription required.

Crunchbase Basic API is free but rate-limited and does not include early-stage
stealth companies. The Pro/Enterprise API is needed for useful coverage.

To implement when credentials are available:
  1. Obtain Crunchbase API key from https://data.crunchbase.com/docs
  2. Set CRUNCHBASE_API_KEY in .env
  3. Set crunchbase.enabled: true in config/policy.yaml
  4. Implement using the /searches/organizations endpoint
  5. Change is_placeholder to False
"""
from __future__ import annotations

import logging

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)


class CrunchbaseAdapter(SourceAdapter):
    source_id = "crunchbase"
    source_name = "Crunchbase"
    source_class = "web"
    is_placeholder = True

    @property
    def enabled(self) -> bool:
        return False  # Placeholder

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        logger.info("Crunchbase adapter is a placeholder — API subscription required")
        return []
