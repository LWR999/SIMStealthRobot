"""Beauhurst adapter. PLACEHOLDER — subscription required.

Beauhurst tracks UK high-growth companies and is directly relevant to the
UK VC deal-likelihood population. This is a high-value future integration.

To implement when credentials are available:
  1. Obtain Beauhurst API access at https://www.beauhurst.com/
  2. Set BEAUHURST_API_KEY in .env
  3. Set beauhurst.enabled: true in config/policy.yaml
  4. Implement using the Beauhurst API
  5. Change is_placeholder to False
"""
from __future__ import annotations

import logging

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)


class BeauhurstAdapter(SourceAdapter):
    source_id = "beauhurst"
    source_name = "Beauhurst"
    source_class = "web"
    is_placeholder = True

    @property
    def enabled(self) -> bool:
        return False  # Placeholder

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        logger.info("Beauhurst adapter is a placeholder — API subscription required")
        return []
