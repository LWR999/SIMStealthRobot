"""LinkedIn founder-signal adapter via Google Custom Search.

Dorls LinkedIn profiles through Google to surface stealth founders —
people who recently left top AI labs or universities to start something
that hasn't yet appeared in PitchBook/Crunchbase.

Setup:
  Shares credentials with GoogleNewsAdapter:
    GOOGLE_NEWS_API_KEY  — Custom Search JSON API key
    GOOGLE_NEWS_CSE_ID   — Custom Search Engine ID
  The CSE must have "Search the entire web" enabled (not restricted to specific
  sites) so that site:linkedin.com queries work correctly.

  Register at: https://programmablesearch.google.com/
  API key at:  https://console.cloud.google.com/ → APIs → Custom Search JSON API

Free tier: 100 queries/day. This adapter uses up to 8 queries per run (40 results max).
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone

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

_CSE_ENDPOINT = "https://www.googleapis.com/customsearch/v1"

# 8 queries × 5 results = up to 40 signals, well within the 100/day free tier.
# Covers: UK spinout founders, ex-top-lab founders, stealth AI/robotics, research
# commercialisation, new company pages, UK deep tech, semiconductor founders.
_QUERIES: list[str] = [
    (
        "site:linkedin.com/in stealth founder "
        '"Cambridge" OR "Oxford" OR "Imperial" OR "UCL" OR "Edinburgh" '
        "AI OR \"machine learning\" OR robotics"
    ),
    (
        "site:linkedin.com/in stealth founder "
        '"ex-DeepMind" OR "ex-Google Brain" OR "ex-OpenAI" '
        'OR "formerly DeepMind" OR "formerly Google Brain"'
    ),
    (
        'site:linkedin.com/in "stealth startup" founder '
        '"artificial intelligence" OR "foundation model" '
        'OR "generative AI" OR LLM'
    ),
    (
        "site:linkedin.com/in stealth founder "
        '"embodied AI" OR "physical AI" OR humanoid '
        'OR "autonomous systems" OR robotics'
    ),
    (
        "site:linkedin.com/in stealth "
        '"spinning out" OR "spun out" OR "spinning up" '
        "founder university AI OR robotics"
    ),
    (
        "site:linkedin.com/company stealth "
        '"artificial intelligence" OR "machine learning" OR robotics '
        '"founded 2024" OR "founded 2025"'
    ),
    (
        "site:linkedin.com/in stealth founder "
        'London OR "United Kingdom" '
        '"deep tech" OR AI OR "machine learning" '
        "2024 OR 2025"
    ),
    (
        "site:linkedin.com/in stealth founder "
        '"ex-Arm" OR "ex-Graphcore" OR "formerly Arm" '
        "OR semiconductor OR \"chip design\""
    ),
]

# Extracts company name after "Founder, CompanyName" or "Co-Founder, CompanyName"
_COMMA_AFTER_FOUNDER_RE = re.compile(
    r"(?:co-)?founder[,\s]+([A-Z][A-Za-z0-9][A-Za-z0-9\s\-\.&]{1,28}?)"
    r"(?=\s*[\|,\-\.]|\s+\||$)",
    re.IGNORECASE,
)
# Extracts company name after "at CompanyName"
_AT_COMPANY_RE = re.compile(
    r"\bat\s+([A-Z][A-Za-z0-9][A-Za-z0-9\s\-\.&]{1,28}?)"
    r"(?=\s*[\|,\-\.]|\s+\||$)",
    re.IGNORECASE,
)
# Extracts company name after "building CompanyName"
_BUILDING_RE = re.compile(
    r"\bbuilding\s+([A-Z][A-Za-z0-9][A-Za-z0-9\s\-\.&]{1,28}?)"
    r"(?=\s*[\|,\-\.]|\s+\||$)",
    re.IGNORECASE,
)

# Company name strings that are actually just generic phrases
_GENERIC_NAMES_RE = re.compile(
    r"^(stealth|stealth startup|a startup|new startup|something new|"
    r"ai|ml|llm|my company|the company|new company|something|"
    r"linkedin|new venture|something exciting|a new company|"
    r"a new venture|an ai startup|a new ai)$",
    re.IGNORECASE,
)

# Known employer orgs that shouldn't be treated as startup names
_KNOWN_ORGS: frozenset[str] = frozenset({
    "deepmind", "google", "google brain", "openai", "microsoft", "meta",
    "apple", "amazon", "waymo", "boston dynamics", "arm", "graphcore",
    "cambridge", "oxford", "imperial", "ucl", "edinburgh", "mit", "stanford",
    "eth zürich", "eth zurich", "nvidia", "anthropic", "cohere", "inflection",
})

# Employer names to check for ex-/formerly/previously patterns
_KNOWN_PREV_EMPLOYERS: list[str] = [
    "DeepMind", "Google Brain", "Google DeepMind", "OpenAI", "Waymo",
    "Boston Dynamics", "Arm", "Graphcore", "Apple", "Meta", "Microsoft",
    "Amazon", "Nvidia", "Anthropic", "Cohere", "Inflection",
    "Cambridge", "Oxford", "Imperial College", "UCL", "Edinburgh",
    "MIT", "Stanford", "ETH Zürich", "ETH Zurich",
]


class LinkedInGoogleAdapter(SourceAdapter):
    source_id = "linkedin_google"
    source_name = "LinkedIn (via Google)"
    source_class = "web"

    def __init__(self) -> None:
        self._api_key = os.getenv("GOOGLE_NEWS_API_KEY", "")
        self._cse_id = os.getenv("GOOGLE_NEWS_CSE_ID", "")

    @property
    def enabled(self) -> bool:
        return bool(self._api_key and self._cse_id)

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        if not self.enabled:
            logger.info(
                "LinkedIn/Google adapter disabled — "
                "GOOGLE_NEWS_API_KEY / GOOGLE_NEWS_CSE_ID not set"
            )
            return []

        signals: list[RawSignal] = []
        now = datetime.now(timezone.utc)

        for query in _QUERIES:
            try:
                items = await self._search(client, query)
                for item in items:
                    sig = self._parse_result(item, now)
                    if sig:
                        signals.append(sig)
            except Exception as exc:
                logger.warning(
                    "LinkedIn/Google query failed [%.60s...]: %s", query, exc
                )

        logger.info(
            "LinkedIn/Google: %d founder signals from %d queries",
            len(signals),
            len(_QUERIES),
        )
        return signals

    async def _search(self, client: httpx.AsyncClient, query: str) -> list[dict]:
        resp = await client.get(
            _CSE_ENDPOINT,
            params={
                "key": self._api_key,
                "cx": self._cse_id,
                "q": query,
                "num": 5,
            },
            timeout=15.0,
        )
        if resp.status_code == 429:
            logger.warning("Google CSE rate limited — skipping remaining queries")
            return []
        if resp.status_code == 403:
            logger.warning("Google CSE quota exceeded or API key invalid (403)")
            return []
        resp.raise_for_status()
        return resp.json().get("items", [])

    def _parse_result(self, item: dict, now: datetime) -> RawSignal | None:
        title = item.get("title", "")
        snippet = item.get("snippet", "")
        link = item.get("link", "")

        if not link or "linkedin.com" not in link:
            return None

        company_name = self._extract_company_name(title, snippet)
        if not company_name:
            return None

        founder_name = self._extract_founder_name(title)
        prev_employer = self._extract_prev_employer(f"{title} {snippet}")

        parts: list[str] = [f"LinkedIn: {title.replace(' | LinkedIn', '').strip()}."]
        if snippet:
            parts.append(snippet.strip())
        if prev_employer:
            parts.append(f"Previously at {prev_employer}.")

        return RawSignal(
            startup_name=company_name,
            snippet=" ".join(parts),
            source_url=link,
            source_class=SourceClass.web,
            source_name=self.source_name,
            observed_at=now,
            source_visibility=SourceVisibility.obscure_public,
            major_3p_presence=Major3PPresence.none,
            reporting_advantage=ReportingAdvantage.pre_3p,
            raw_metadata={
                "founder_name": founder_name,
                "prev_employer": prev_employer,
                "linkedin_url": link,
                "source": "linkedin_google_search",
            },
        )

    # Trailing lowercase words like "in stealth", "at scale", "for healthcare"
    _TRAILING_PREP_RE = re.compile(r"\s+[a-z][a-z\s]*$")

    def _extract_company_name(self, title: str, snippet: str) -> str | None:
        title_clean = title.replace(" | LinkedIn", "").strip()
        for text in (title_clean, snippet):
            for pattern in (_COMMA_AFTER_FOUNDER_RE, _AT_COMPANY_RE, _BUILDING_RE):
                m = pattern.search(text)
                if m:
                    name = m.group(1).strip().rstrip(".,|-")
                    name = self._TRAILING_PREP_RE.sub("", name).strip()
                    if self._is_valid_company_name(name):
                        return name
        return None

    def _is_valid_company_name(self, name: str) -> bool:
        if not name or len(name) < 3 or len(name) > 50:
            return False
        if not name[0].isupper():
            return False
        if _GENERIC_NAMES_RE.match(name):
            return False
        if name.lower() in _KNOWN_ORGS:
            return False
        return True

    def _extract_founder_name(self, title: str) -> str | None:
        m = re.match(r"^(.+?)\s*-\s*", title)
        if not m:
            return None
        candidate = m.group(1).strip()
        words = candidate.split()
        if 2 <= len(words) <= 3 and all(w[0].isupper() for w in words if w):
            return candidate
        return None

    def _extract_prev_employer(self, text: str) -> str | None:
        pattern = re.compile(
            r"\b(?:ex-|formerly\s+|previously\s+(?:at\s+)?)"
            r"(" + "|".join(re.escape(o) for o in _KNOWN_PREV_EMPLOYERS) + r")",
            re.IGNORECASE,
        )
        m = pattern.search(text)
        return m.group(1) if m else None
