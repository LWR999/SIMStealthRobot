"""arXiv API adapter. IMPLEMENTED — no API key required.

Searches for recent papers in AI/ML/robotics categories where at least one
author lists a non-academic affiliation, signalling researcher → entrepreneur
transition or academic-industry collaboration.
"""
from __future__ import annotations

import logging
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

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

_API_BASE = "https://export.arxiv.org/api/query"
_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

_CATEGORIES = ["cs.LG", "cs.AI", "cs.RO", "cs.CV", "cs.NE", "cs.CL", "eess.SY"]

# Affiliation keywords that suggest a company rather than a university
_COMPANY_SIGNALS = [
    r"\b(?:inc|ltd|llc|corp|gmbh|sas|plc)\b",
    r"\blab(?:s|oratories?)?\b(?!\s+(?:of|at|university|college|institute))",
    r"\btechnolog(?:y|ies)\b",
    r"\bai\b(?!\s+(?:lab|center|institute|group|department))",
    r"\brobotic(?:s)?\b",
]
_COMPANY_RE = re.compile("|".join(_COMPANY_SIGNALS), re.IGNORECASE)

# Known academic institution patterns to exclude
_ACADEMIC_RE = re.compile(
    r"\b(?:university|universit[äéè]|college|institute|school|department|faculty|"
    r"inria|cnrs|mpii|mpi|ntu|eth|epfl|mit|stanford|oxford|cambridge|"
    r"deepmind|google brain|microsoft research|meta ai|openai|anthropic)\b",
    re.IGNORECASE,
)


class ArxivAdapter(SourceAdapter):
    source_id = "arxiv"
    source_name = "arXiv"
    source_class = "publication"

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        signals: list[RawSignal] = []
        search_date = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y%m%d")

        for category in _CATEGORIES:
            try:
                entries = await self._query_category(client, category, search_date)
                for entry in entries:
                    signal = self._entry_to_signal(entry, config)
                    if signal:
                        signals.append(signal)
            except Exception as exc:
                logger.warning("arXiv category %s fetch failed: %s", category, exc)

        logger.info("arXiv: fetched %d signals", len(signals))
        return signals

    async def _query_category(
        self, client: httpx.AsyncClient, category: str, from_date: str
    ) -> list[ET.Element]:
        params = {
            "search_query": f"cat:{category} AND submittedDate:[{from_date}0000 TO *]",
            "start": 0,
            "max_results": 50,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{_API_BASE}?{urlencode(params)}"
        resp = await client.get(url, timeout=20.0)
        resp.raise_for_status()
        root = ET.fromstring(resp.text)
        return root.findall("atom:entry", _NS)

    def _entry_to_signal(self, entry: ET.Element, config: AppConfig) -> RawSignal | None:
        title_el = entry.find("atom:title", _NS)
        summary_el = entry.find("atom:summary", _NS)
        id_el = entry.find("atom:id", _NS)

        if title_el is None or id_el is None:
            return None

        title = (title_el.text or "").strip()
        summary = (summary_el.text or "").strip()[:500]
        arxiv_url = (id_el.text or "").strip()

        # Collect all author affiliations
        affiliations: list[str] = []
        for author in entry.findall("atom:author", _NS):
            aff_el = author.find("arxiv:affiliation", _NS)
            if aff_el is not None and aff_el.text:
                affiliations.append(aff_el.text.strip())

        # Look for company-like affiliations
        company_affiliations = [
            a for a in affiliations
            if _COMPANY_RE.search(a) and not _ACADEMIC_RE.search(a)
        ]

        if not company_affiliations:
            return None

        company_name = self._best_company_name(company_affiliations)
        published_el = entry.find("atom:published", _NS)
        observed_at = datetime.now(timezone.utc)
        if published_el is not None and published_el.text:
            try:
                observed_at = datetime.fromisoformat(published_el.text.replace("Z", "+00:00"))
            except ValueError:
                pass

        snippet = (
            f'Paper "{title}" ({summary[:200]}...) '
            f"has author(s) affiliated with: {', '.join(company_affiliations[:3])}. "
            f"Suggests researcher-to-entrepreneur transition or academic-industry spinout."
        )

        return RawSignal(
            startup_name=company_name,
            snippet=snippet,
            source_url=arxiv_url,
            source_class=SourceClass.publication,
            source_name=self.source_name,
            observed_at=observed_at,
            source_visibility=SourceVisibility.obscure_public,
            major_3p_presence=Major3PPresence.none,
            reporting_advantage=ReportingAdvantage.pre_3p,
            raw_metadata={
                "arxiv_title": title,
                "affiliations": affiliations,
                "company_affiliations": company_affiliations,
            },
        )

    def _best_company_name(self, affiliations: list[str]) -> str:
        """Extract the most plausible company name from an affiliation string."""
        for aff in affiliations:
            # Strip academic qualifiers and return cleaned affiliation
            cleaned = re.sub(r",.*", "", aff).strip()  # Take first comma-separated part
            if len(cleaned) > 3:
                return cleaned
        return affiliations[0]
