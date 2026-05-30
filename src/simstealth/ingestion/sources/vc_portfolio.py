"""VC firm portfolio page scraper. IMPLEMENTED — no API key required.

Role: VISIBILITY CHECK, not primary discovery.

Companies found ONLY on a VC portfolio page are already publicly announced —
they will be in PitchBook. This adapter exists to:
  1. Enrich candidates already found via pre-3P sources (Companies House,
     arXiv, RSS) by confirming a firm association.
  2. Detect same-day announcements: a company not seen yesterday but
     appearing on a portfolio page today.

Signals from this source are tagged post_3p and only elevate a candidate's
firm_match score. They do not surface new candidates on their own.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

import httpx
from bs4 import BeautifulSoup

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

_HEADERS = {
    "User-Agent": "SIMStealthRobot/1.0 (research; contact via GitHub)"
}


class VCPortfolioAdapter(SourceAdapter):
    source_id = "vc_portfolio"
    source_name = "VC Portfolio Pages"
    source_class = "portfolio"

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        signals: list[RawSignal] = []

        for tier_id, firm in config.firms.all_firms():
            if not firm.portfolio_url:
                continue
            try:
                firm_signals = await self._scrape_portfolio(
                    client, firm.portfolio_url, firm.name, tier_id
                )
                signals.extend(firm_signals)
            except Exception as exc:
                logger.warning("Portfolio scrape failed for %s: %s", firm.name, exc)

        logger.info("VC portfolio: scraped %d signals", len(signals))
        return signals

    async def _scrape_portfolio(
        self,
        client: httpx.AsyncClient,
        url: str,
        firm_name: str,
        firm_tier: str,
    ) -> list[RawSignal]:
        resp = await client.get(url, headers=_HEADERS, timeout=20.0, follow_redirects=True)
        if resp.status_code >= 400:
            logger.debug("Portfolio %s returned %s", url, resp.status_code)
            return []

        soup = BeautifulSoup(resp.text, "html.parser")
        company_names = self._extract_company_names(soup, url)

        now = datetime.now(timezone.utc)
        signals: list[RawSignal] = []
        for name in company_names:
            signals.append(RawSignal(
                startup_name=name,
                snippet=(
                    f"{name} appears in the portfolio of {firm_name} "
                    f"({firm_tier}) at {url}."
                ),
                source_url=url,
                source_class=SourceClass.portfolio,
                source_name=f"{firm_name} Portfolio",
                observed_at=now,
                # Listed on a VC portfolio page = mainstream public
                source_visibility=SourceVisibility.mainstream_public,
                major_3p_presence=Major3PPresence.already_listed,
                reporting_advantage=ReportingAdvantage.post_3p,
                raw_metadata={
                    "firm_name": firm_name,
                    "firm_tier": firm_tier,
                    "portfolio_url": url,
                },
            ))
        return signals

    def _extract_company_names(self, soup: BeautifulSoup, page_url: str) -> list[str]:
        """Best-effort extraction of portfolio company names from a page."""
        candidates: set[str] = set()

        # Strategy 1: look for links with company-name patterns
        for a in soup.find_all("a", href=True):
            text = a.get_text(strip=True)
            if self._looks_like_company_name(text):
                candidates.add(text)

        # Strategy 2: look for heading elements in cards/grid sections
        for tag in ["h2", "h3", "h4"]:
            for el in soup.find_all(tag):
                text = el.get_text(strip=True)
                if self._looks_like_company_name(text):
                    candidates.add(text)

        # Strategy 3: elements with class names suggesting company cards
        for class_hint in ["company", "portfolio", "startup", "investment"]:
            for el in soup.find_all(class_=re.compile(class_hint, re.I)):
                text = el.get_text(strip=True)
                # Extract first line-ish chunk
                first_line = text.split("\n")[0].strip()
                if self._looks_like_company_name(first_line):
                    candidates.add(first_line)

        return list(candidates)[:50]  # Cap per firm

    # Patterns that indicate non-company strings
    _REJECT_PATTERNS = re.compile(
        r"(backed|since|status|private|active|portfolio|invest|fund|partner|team|"
        r"learn more|read more|view|see all|see more|our companies|companies|"
        r"contact|about|careers|jobs|press|news|blog|home|next|back|prev|"
        r"filter|search|sort|all sectors|all stages|seed|series|growth|"
        r"venture|capital|equity|founded|location|sector|stage|raised)",
        re.IGNORECASE,
    )
    # Common first-name patterns suggesting a person, not a company
    _PERSON_NAME_RE = re.compile(
        r"^(Mr|Mrs|Ms|Dr|Prof)\.?\s+[A-Z]|^[A-Z][a-z]+\s+[A-Z][a-z]+$"
    )

    def _looks_like_company_name(self, text: str) -> bool:
        text = text.strip()
        if not text or len(text) < 3 or len(text) > 50:
            return False
        if not text[0].isupper():
            return False
        words = text.split()
        if len(words) > 5:
            return False
        if self._REJECT_PATTERNS.search(text):
            return False
        if self._PERSON_NAME_RE.match(text):
            return False
        # Reject all-caps strings of > 4 chars (likely section headings)
        if text.isupper() and len(text) > 4:
            return False
        # Reject strings that are just a single common English word
        nav_words = {"home", "about", "team", "blog", "contact", "press",
                     "invest", "fund", "overview", "mission", "vision"}
        if text.lower() in nav_words:
            return False
        return True
