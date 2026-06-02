"""Semantic Scholar adapter. IMPLEMENTED — optional API key for higher rate limits.

Searches recent AI/ML/robotics papers for authors affiliated with companies
rather than universities — the strongest pre-3P signal for research-led startups.

Semantic Scholar enriches author profiles with verified institutional affiliations,
making it more reliable than arXiv's optional metadata field.

Setup (optional):
  SEMANTIC_SCHOLAR_API_KEY — raises rate limit from ~100 req/5min to 1 req/sec
  Register at: https://www.semanticscholar.org/product/api
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from datetime import datetime, timedelta, timezone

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

_S2_BASE = "https://api.semanticscholar.org/graph/v1"
_PAPER_FIELDS = (
    "title,abstract,authors,authors.affiliations,"
    "publicationDate,externalIds,openAccessPdf,year"
)

# Targeted queries — each covers a different part of the theme map
_QUERIES = [
    "foundation model large language model deployment production",
    "embodied AI robotics manipulation autonomous systems",
    "AI inference optimization edge deployment",
    "drug discovery AI machine learning biotech",
    "AI safety alignment interpretability",
    "computer vision synthetic data generative",
]

# Same company/academic filters as arXiv adapter
_COMPANY_RE = re.compile(
    r"\b(?:inc|ltd|llc|corp|gmbh|sas|plc|s\.a\.|b\.v\.)\b"
    r"|\btechnolog(?:y|ies)\b"
    r"|\blab(?:s|oratories?)?\b(?!\s+(?:of|at|university|college|institute))"
    r"|\bai\b(?!\s+(?:lab|center|institute|group|department|research))"
    r"|\brobotic(?:s)?\b",
    re.IGNORECASE,
)
_ACADEMIC_RE = re.compile(
    r"\b(?:university|universit[äéè]|college|institute|school|department|faculty|"
    r"inria|cnrs|mpii|mpi|ntu|eth|epfl|mit|stanford|oxford|cambridge|"
    r"deepmind|google\s*brain|microsoft\s*research|meta\s*(?:ai|research)|"
    r"openai|anthropic|allen\s*institute)\b",
    re.IGNORECASE,
)


class SemanticScholarAdapter(SourceAdapter):
    source_id = "semantic_scholar"
    source_name = "Semantic Scholar"
    source_class = "publication"

    def __init__(self) -> None:
        self._api_key = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")

    @property
    def enabled(self) -> bool:
        return True  # Works without an API key at low volume

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        lookback_days = config.policy.signal_lookback_days
        cutoff = (datetime.now(timezone.utc) - timedelta(days=lookback_days)).strftime("%Y-%m-%d")
        signals: list[RawSignal] = []
        seen_paper_ids: set[str] = set()

        headers = {}
        if self._api_key:
            headers["x-api-key"] = self._api_key

        for i, query in enumerate(_QUERIES):
            if i > 0:
                await asyncio.sleep(2.0)  # stay within unauthenticated rate limits
            try:
                papers = await self._search(client, query, cutoff, headers)
                for paper in papers:
                    pid = paper.get("paperId", "")
                    if pid in seen_paper_ids:
                        continue
                    seen_paper_ids.add(pid)
                    signal = self._paper_to_signal(paper)
                    if signal:
                        signals.append(signal)
            except Exception as exc:
                logger.warning("Semantic Scholar query failed [%.50s]: %s", query, exc)

        logger.info("Semantic Scholar: %d signals from %d queries", len(signals), len(_QUERIES))
        return signals

    async def _search(
        self,
        client: httpx.AsyncClient,
        query: str,
        cutoff: str,
        headers: dict,
    ) -> list[dict]:
        params = {
            "query": query,
            "fields": _PAPER_FIELDS,
            "limit": 50,
            "publicationDateOrYear": f"{cutoff}:",
        }
        for attempt in range(3):
            resp = await client.get(
                f"{_S2_BASE}/paper/search",
                params=params,
                headers=headers,
                timeout=20.0,
            )
            if resp.status_code == 429:
                wait = 15 * (attempt + 1)
                logger.warning("Semantic Scholar rate limited — waiting %ds", wait)
                await asyncio.sleep(wait)
                continue
            if resp.status_code == 400:
                logger.debug("Semantic Scholar bad request for query: %s", query[:60])
                return []
            resp.raise_for_status()
            return resp.json().get("data", [])
        return []

    # Email domains and intro patterns in abstracts (same as arXiv fallback)
    _EMAIL_RE = re.compile(
        r"[\w.+-]+@([\w-]+\.(?:ai|io|tech|co|com|xyz|run|dev))\b",
        re.IGNORECASE,
    )
    _INTRO_RE = re.compile(
        r"(?:we\s+at|from|at|introduced\s+by)\s+([A-Z][A-Za-z0-9\s\-\.]{2,30}?)[\s,\.]",
    )

    def _paper_to_signal(self, paper: dict) -> RawSignal | None:
        title = paper.get("title") or ""
        abstract = paper.get("abstract") or ""
        pub_date = paper.get("publicationDate") or ""

        # Path 1: author affiliation metadata (often empty in S2 bulk search)
        company_affiliations: list[str] = []
        for author in paper.get("authors") or []:
            for aff in author.get("affiliations") or []:
                if aff and _COMPANY_RE.search(aff) and not _ACADEMIC_RE.search(aff):
                    company_affiliations.append(aff)

        # Path 2: abstract text — email domains and intro company mentions
        if not company_affiliations and abstract:
            for m in self._EMAIL_RE.finditer(abstract):
                domain = m.group(1)
                if not _ACADEMIC_RE.search(domain):
                    company_affiliations.append(domain)
            for m in self._INTRO_RE.finditer(abstract):
                candidate = m.group(1).strip()
                if (len(candidate) >= 3
                        and _COMPANY_RE.search(candidate)
                        and not _ACADEMIC_RE.search(candidate)):
                    company_affiliations.append(candidate)

        if not company_affiliations:
            return None

        # Use the most distinctive affiliation as the startup name
        company_name = self._best_name(company_affiliations)

        # Build source URL — prefer DOI, fall back to arXiv, then S2 page
        external_ids = paper.get("externalIds") or {}
        if external_ids.get("ArXiv"):
            source_url = f"https://arxiv.org/abs/{external_ids['ArXiv']}"
        elif external_ids.get("DOI"):
            source_url = f"https://doi.org/{external_ids['DOI']}"
        else:
            source_url = f"https://www.semanticscholar.org/paper/{paper.get('paperId', '')}"

        try:
            observed_at = (
                datetime.fromisoformat(pub_date).replace(tzinfo=timezone.utc)
                if pub_date else datetime.now(timezone.utc)
            )
        except ValueError:
            observed_at = datetime.now(timezone.utc)

        snippet = (
            f'S2: "{title}". '
            f'{abstract[:300].strip()}... '
            f"Company affiliation(s): {', '.join(dict.fromkeys(company_affiliations[:4]))}."
        )

        return RawSignal(
            startup_name=company_name,
            snippet=snippet,
            source_url=source_url,
            source_class=SourceClass.publication,
            source_name=self.source_name,
            observed_at=observed_at,
            source_visibility=SourceVisibility.obscure_public,
            major_3p_presence=Major3PPresence.none,
            reporting_advantage=ReportingAdvantage.pre_3p,
            raw_metadata={
                "s2_title": title,
                "company_affiliations": list(dict.fromkeys(company_affiliations)),
                "pub_date": pub_date,
                "authors": authors[:5],
            },
        )

    def _best_name(self, affiliations: list[str]) -> str:
        # Prefer shorter, cleaner names; strip trailing comma-separated qualifiers
        candidates = sorted(
            {re.sub(r",.*", "", a).strip() for a in affiliations},
            key=len,
        )
        for name in candidates:
            if len(name) >= 3:
                return name
        return affiliations[0]
