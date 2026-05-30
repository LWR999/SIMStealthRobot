"""Companies House REST API adapter. IMPLEMENTED — free API key required.

Register at: https://developer.company-information.service.gov.uk/
Set COMPANIES_HOUSE_API_KEY in .env to activate.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

import httpx
from datetime import timedelta

from simstealth.config.models import AppConfig
from simstealth.entity.model import (
    Major3PPresence,
    RawSignal,
    ReportingAdvantage,
    SourceClass,
    SourceVisibility,
)
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)

_BASE_URL = "https://api.company-information.service.gov.uk"

# SIC codes associated with tech / AI / deeptech companies
_TARGET_SIC_CODES = [
    "62012",  # Business and domestic software development
    "62020",  # IT consultancy
    "62090",  # Other IT service activities
    "72190",  # R&D on natural sciences and engineering
    "72200",  # R&D on social sciences and humanities
    "63110",  # Data processing, hosting
    "63120",  # Web portals
]


class CompaniesHouseAdapter(SourceAdapter):
    source_id = "companies_house"
    source_name = "Companies House"
    source_class = "registry"

    def __init__(self) -> None:
        self._api_key = os.getenv("COMPANIES_HOUSE_API_KEY", "")

    @property
    def enabled(self) -> bool:
        return bool(self._api_key)

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        if not self._api_key:
            logger.info("Companies House adapter disabled — COMPANIES_HOUSE_API_KEY not set")
            return []

        signals: list[RawSignal] = []
        now = datetime.now(timezone.utc)

        for sic in _TARGET_SIC_CODES:
            try:
                results = await self._search_by_sic(client, sic)
                for company in results:
                    snippet = self._build_snippet(company)
                    signals.append(RawSignal(
                        startup_name=company.get("title", "Unknown"),
                        snippet=snippet,
                        source_url=f"https://find-and-update.company-information.service.gov.uk/company/{company.get('company_number', '')}",
                        source_class=SourceClass.registry,
                        source_name=self.source_name,
                        observed_at=now,
                        source_visibility=SourceVisibility.obscure_public,
                        major_3p_presence=Major3PPresence.none,
                        reporting_advantage=ReportingAdvantage.pre_3p,
                        raw_metadata={
                            "company_number": company.get("company_number"),
                            "company_status": company.get("company_status"),
                            "date_of_creation": company.get("date_of_creation"),
                            "location": self._extract_location(company),
                            "sic_codes": company.get("sic_codes", []),
                        },
                    ))
            except Exception as exc:
                logger.warning("Companies House SIC %s fetch failed: %s", sic, exc)

        logger.info("Companies House: fetched %d signals", len(signals))
        return signals

    async def _search_by_sic(self, client: httpx.AsyncClient, sic_code: str) -> list[dict]:
        """Search for recently incorporated companies with the given SIC code.

        Only returns companies incorporated within the lookback window (default 180 days).
        Companies older than this are likely already indexed in PitchBook/Crunchbase.
        """
        lookback_days = 180
        incorporated_from = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        params = {
            "q": "*",
            "sic_codes": sic_code,
            "company_status": "active",
            "company_type": "ltd,llp,plc",
            "incorporated_from": incorporated_from,
            "size": 20,
        }
        resp = await client.get(
            f"{_BASE_URL}/advanced-search/companies",
            params=params,
            auth=(self._api_key, ""),
            timeout=15.0,
        )
        if resp.status_code == 429:
            logger.warning("Companies House rate limited")
            return []
        resp.raise_for_status()
        data = resp.json()
        return data.get("items", [])

    def _build_snippet(self, company: dict) -> str:
        name = company.get("title", "Unknown")
        number = company.get("company_number", "")
        status = company.get("company_status", "")
        created = company.get("date_of_creation", "")
        sics = ", ".join(company.get("sic_codes", []))
        location = self._extract_location(company)
        return (
            f"{name} (#{number}) is an active {status} company incorporated {created}"
            f"{', based in ' + location if location else ''}. SIC: {sics}."
        )

    def _extract_location(self, company: dict) -> str:
        addr = company.get("registered_office_address", {})
        parts = [
            addr.get("locality", ""),
            addr.get("region", ""),
            addr.get("country", ""),
        ]
        return ", ".join(p for p in parts if p)
