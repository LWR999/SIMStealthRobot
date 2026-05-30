"""SourceAdapter abstract base class. Every source implements this interface."""
from __future__ import annotations

from abc import ABC, abstractmethod

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.model import RawSignal


class SourceAdapter(ABC):
    source_id: str
    source_name: str
    source_class: str
    is_placeholder: bool = False   # True for sources requiring paid credentials

    @abstractmethod
    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        """Fetch signals from this source.

        Must return an empty list rather than raise on recoverable errors
        (network timeouts, rate limits, empty results). Log errors internally.
        Unrecoverable config errors (missing required API key) should raise.
        """

    @property
    def enabled(self) -> bool:
        return True
