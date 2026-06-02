"""arXiv API adapter. IMPLEMENTED — no API key required.

Searches recent AI/ML/robotics papers for company-affiliated authors:
researchers who have left academia to found or join a startup, evidenced by
a non-academic affiliation in the paper metadata or abstract.

Two detection paths:
  1. Affiliation metadata: author.affiliation field in the Atom feed
  2. Abstract fallback: company name in abstract email domains or explicit mentions
     (for the majority of papers where affiliation metadata is absent)

Rate limit: arXiv rate-limits rapid requests. Categories are queried
sequentially with a short pause between them.
"""
from __future__ import annotations

import asyncio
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

# Affiliation looks like a company (not a university)
_COMPANY_SIGNALS = re.compile(
    r"\b(?:inc|ltd|llc|corp|gmbh|sas|plc|s\.a\.|b\.v\.)\b"
    r"|\btechnolog(?:y|ies)\b"
    r"|\blab(?:s|oratories?)?\b(?!\s+(?:of|at|university|college|institute))"
    r"|\bai\b(?!\s+(?:lab|center|institute|group|department|research))"
    r"|\brobotic(?:s)?\b",
    re.IGNORECASE,
)

# Definitely academic — exclude these
_ACADEMIC_SIGNALS = re.compile(
    r"\b(?:university|universit[äéè]|college|institute|school|department|faculty|"
    r"inria|cnrs|mpii|mpi|ntu|eth|epfl|mit|stanford|oxford|cambridge|"
    r"deepmind|google\s*brain|microsoft\s*research|meta\s*(?:ai|research)|"
    r"openai|anthropic|allen\s*institute)\b",
    re.IGNORECASE,
)

# Email domain patterns in abstracts that suggest a company
# Matches foo@company.ai, foo@company.io etc. (not .edu, .ac.xx)
_EMAIL_RE = re.compile(
    r"[\w.+-]+@([\w-]+\.(?:ai|io|tech|co|com|xyz|run|dev))\b",
    re.IGNORECASE,
)

# "We at Foo" / "Foo is a startup" / "Foo Inc" patterns in abstracts
_INTRO_RE = re.compile(
    r"(?:we\s+at|from|at|introduced\s+by)\s+([A-Z][A-Za-z0-9\s\-\.]{2,30}?)[\s,\.]",
)

# Affiliation strings that appear in author metadata with company markers
# Catches "Foo AI, London" or "Bar Robotics Ltd" in the affiliation field
_AFF_COMPANY_RE = re.compile(
    r"^([A-Z][A-Za-z0-9][A-Za-z0-9\s\-\.&]{2,35}?)"
    r"(?:\s*,|\s+(?:Inc|Ltd|LLC|GmbH|SAS|PLC|Corp|AI|Labs?|Technologies?|Robotics?|Systems?))",
    re.IGNORECASE,
)


class ArxivAdapter(SourceAdapter):
    source_id = "arxiv"
    source_name = "arXiv"
    source_class = "publication"

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        signals: list[RawSignal] = []
        lookback_days = config.policy.signal_lookback_days
        cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)

        for i, category in enumerate(_CATEGORIES):
            if i > 0:
                await asyncio.sleep(3.0)  # arXiv recommends ≥3s between requests
            try:
                entries = await self._query_category(client, category, cutoff)
                for entry in entries:
                    signal = self._entry_to_signal(entry)
                    if signal:
                        signals.append(signal)
            except Exception as exc:
                logger.warning("arXiv category %s fetch failed: %s", category, exc)

        logger.info("arXiv: fetched %d signals", len(signals))
        return signals

    async def _query_category(
        self, client: httpx.AsyncClient, category: str, cutoff: datetime
    ) -> list[ET.Element]:
        # Do NOT use submittedDate range filter in the query — combining it with
        # a category filter causes arXiv's search index to 503/timeout consistently.
        # Instead: fetch recent papers sorted by date, filter post-hoc in Python.
        params = {
            "search_query": f"cat:{category}",
            "start": 0,
            "max_results": 50,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
        url = f"{_API_BASE}?{urlencode(params)}"
        for attempt in range(3):
            resp = await client.get(url, timeout=30.0)
            if resp.status_code == 429:
                wait = 10 * (attempt + 1)
                logger.warning("arXiv rate limited on %s — waiting %ds", category, wait)
                await asyncio.sleep(wait)
                continue
            resp.raise_for_status()
            root = ET.fromstring(resp.text)
            all_entries = root.findall("atom:entry", _NS)
            # Filter to entries within the lookback window
            recent = []
            for entry in all_entries:
                pub_el = entry.find("atom:published", _NS)
                if pub_el is not None and pub_el.text:
                    try:
                        pub_dt = datetime.fromisoformat(pub_el.text.replace("Z", "+00:00"))
                        if pub_dt >= cutoff:
                            recent.append(entry)
                    except ValueError:
                        recent.append(entry)
            return recent
        logger.warning("arXiv %s: gave up after 3 rate-limit retries", category)
        return []

    def _entry_to_signal(self, entry: ET.Element) -> RawSignal | None:
        title_el = entry.find("atom:title", _NS)
        summary_el = entry.find("atom:summary", _NS)
        id_el = entry.find("atom:id", _NS)

        if title_el is None or id_el is None:
            return None

        title = (title_el.text or "").strip()
        abstract = (summary_el.text or "").strip() if summary_el is not None else ""
        arxiv_url = (id_el.text or "").strip()

        # Path 1: explicit affiliation metadata
        company_affiliations = self._affiliations_from_metadata(entry)

        # Path 2: abstract text — email domains and intro patterns
        if not company_affiliations:
            company_affiliations = self._affiliations_from_abstract(abstract)

        if not company_affiliations:
            return None

        company_name = self._best_company_name(company_affiliations)

        published_el = entry.find("atom:published", _NS)
        observed_at = datetime.now(timezone.utc)
        if published_el is not None and published_el.text:
            try:
                observed_at = datetime.fromisoformat(
                    published_el.text.replace("Z", "+00:00")
                )
            except ValueError:
                pass

        snippet = (
            f'arXiv: "{title}". '
            f'{abstract[:250].strip()}... '
            f"Author affiliation(s): {', '.join(company_affiliations[:3])}."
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
                "affiliations": company_affiliations,
                "authors": authors[:5],
            },
        )

    def _affiliations_from_metadata(self, entry: ET.Element) -> list[str]:
        """Extract company-like affiliations from Atom feed author metadata."""
        affiliations: list[str] = []
        for author in entry.findall("atom:author", _NS):
            aff_el = author.find("arxiv:affiliation", _NS)
            if aff_el is not None and aff_el.text:
                aff = aff_el.text.strip()
                if _COMPANY_SIGNALS.search(aff) and not _ACADEMIC_SIGNALS.search(aff):
                    affiliations.append(aff)
                # Also try extracting the company name from "CompanyName, City" format
                elif not _ACADEMIC_SIGNALS.search(aff):
                    m = _AFF_COMPANY_RE.match(aff)
                    if m:
                        affiliations.append(m.group(1).strip())
        return affiliations

    def _affiliations_from_abstract(self, abstract: str) -> list[str]:
        """Fall back to scanning abstract for company email domains and mentions."""
        found: list[str] = []

        # Company email domains (e.g. author@spinout.ai)
        for m in _EMAIL_RE.finditer(abstract):
            domain = m.group(1)
            if not _ACADEMIC_SIGNALS.search(domain):
                found.append(domain)

        # Explicit company intro patterns
        for m in _INTRO_RE.finditer(abstract):
            candidate = m.group(1).strip()
            if (
                len(candidate) >= 3
                and _COMPANY_SIGNALS.search(candidate)
                and not _ACADEMIC_SIGNALS.search(candidate)
            ):
                found.append(candidate)

        return found

    def _best_company_name(self, affiliations: list[str]) -> str:
        for aff in affiliations:
            cleaned = re.sub(r",.*", "", aff).strip()
            if len(cleaned) > 3:
                return cleaned
        return affiliations[0]
