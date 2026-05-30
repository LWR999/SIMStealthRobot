"""PitchBook adapter. PLACEHOLDER — subscription required.

PitchBook does not offer a public API. Access requires a PitchBook subscription
with API access enabled. This adapter is a placeholder with the correct interface.

To implement when credentials are available:
  1. Obtain PitchBook API credentials
  2. Set PITCHBOOK_API_KEY in .env
  3. Set pitchbook.enabled: true in config/policy.yaml
  4. Implement _search_companies() using the PitchBook API
  5. Change is_placeholder to False
"""
from __future__ import annotations

import logging
import os

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)


class PitchBookAdapter(SourceAdapter):
    source_id = "pitchbook"
    source_name = "PitchBook"
    source_class = "web"
    is_placeholder = True

    @property
    def enabled(self) -> bool:
        return False  # Placeholder

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        logger.info("PitchBook adapter is a placeholder — subscription credentials required")
        return []
