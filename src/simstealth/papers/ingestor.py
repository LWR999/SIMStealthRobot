"""Fetch and score research papers from arXiv and Semantic Scholar.

Runs separately from the company discovery pipeline with a longer lookback
window (default 180 days). Returns top N papers by watch_score.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from simstealth.papers.filter import score_paper
from simstealth.papers.model import ScoredPaper

logger = logging.getLogger(__name__)

_ARXIV_BASE = "https://export.arxiv.org/api/query"
_S2_BASE = "https://api.semanticscholar.org/graph/v1"
_NS = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

_ARXIV_CATEGORIES = ["cs.LG", "cs.AI", "cs.RO", "cs.CV", "cs.CL"]

_S2_PAPER_FIELDS = (
    "title,abstract,authors,authors.affiliations,"
    "publicationDate,externalIds,year"
)

# Queries tuned for compute-intensive AI with deployment/commercialisation signal
_S2_QUERIES: list[str] = [
    "large language model inference deployment production serving latency",
    "foundation model training scaling distributed GPU compute",
    "embodied AI robotics physical manipulation real-world deployment",
    "drug discovery AI machine learning molecular protein clinical",
    "autonomous systems edge AI real-time deployment inference",
    "vertical AI enterprise deployment fine-tuning production",
]

_COMPANY_RE = re.compile(
    r"\b(?:inc|ltd|llc|corp|gmbh|sas|plc)\b"
    r"|\btechnolog(?:y|ies)\b"
    r"|\bai\b(?!\s+(?:lab|center|institute|group|department|research))"
    r"|\brobotic(?:s)?\b",
    re.IGNORECASE,
)
_ACADEMIC_RE = re.compile(
    r"\b(?:university|college|institute|school|department|inria|cnrs|eth|epfl|"
    r"mit|stanford|oxford|cambridge|deepmind|google brain|microsoft research|"
    r"meta ai|openai|anthropic)\b",
    re.IGNORECASE,
)


async def fetch_papers(
    client: httpx.AsyncClient,
    lookback_days: int = 180,
    top_n: int = 10,
) -> list[ScoredPaper]:
    """Fetch, filter, score, and LLM-evaluate papers. Returns top_n by watch_score."""
    from simstealth.papers.llm_evaluator import evaluate_papers

    cutoff = datetime.now(timezone.utc) - timedelta(days=lookback_days)
    api_key = os.getenv("SEMANTIC_SCHOLAR_API_KEY", "")

    arxiv_task = _fetch_arxiv(client, cutoff)
    s2_task = _fetch_s2(client, cutoff, api_key)

    arxiv_papers, s2_papers = await asyncio.gather(arxiv_task, s2_task)

    # Deduplicate by paper_id
    seen: set[str] = set()
    all_papers: list[ScoredPaper] = []
    for p in arxiv_papers + s2_papers:
        key = p.paper_id or p.title[:60]
        if key not in seen:
            seen.add(key)
            all_papers.append(p)

    # Pre-filter to top candidates before spending LLM tokens
    all_papers.sort(key=lambda p: p.watch_score, reverse=True)
    candidates_for_llm = all_papers[:min(top_n * 3, 30)]

    # LLM evaluation pass (runs synchronously inside thread to avoid blocking)
    if candidates_for_llm:
        papers_data = [
            {
                "title": p.title,
                "abstract": p.abstract,
                "affiliations": p.company_affiliations,
            }
            for p in candidates_for_llm
        ]
        llm_results = await asyncio.get_event_loop().run_in_executor(
            None, evaluate_papers, papers_data
        )
        for paper, llm in zip(candidates_for_llm, llm_results):
            if not llm:
                continue
            paper.llm_evaluated = True
            # Override keyword scores with LLM scores
            intensity_map = {"high": "high", "medium": "medium", "low": "low"}
            paper.compute_intensity = intensity_map.get(llm.get("compute_intensity", ""), paper.compute_intensity)
            paper.compute_profile = llm.get("compute_profile", paper.compute_profile)
            paper.aws_alignment = llm.get("aws_alignment", paper.aws_alignment)
            paper.industry_relevance = llm.get("commercialisation_reasoning", paper.industry_relevance)[:120]
            paper.digest_summary = llm.get("digest_summary", "")
            paper.commercialisation_reasoning = llm.get("commercialisation_reasoning", "")
            # LLM watch_score replaces keyword score
            llm_score = float(llm.get("watch_score", paper.watch_score))
            paper.watch_score = round(llm_score, 3)

    # Re-sort after LLM scoring and return top N
    all_papers.sort(key=lambda p: p.watch_score, reverse=True)
    logger.info(
        "Papers: %d arXiv + %d S2 → %d after dedup → %d LLM-evaluated → returning top %d",
        len(arxiv_papers), len(s2_papers), len(all_papers),
        sum(1 for p in candidates_for_llm if p.llm_evaluated), top_n,
    )
    return all_papers[:top_n]


async def _fetch_arxiv(
    client: httpx.AsyncClient, cutoff: datetime
) -> list[ScoredPaper]:
    papers: list[ScoredPaper] = []

    for i, category in enumerate(_ARXIV_CATEGORIES):
        if i > 0:
            await asyncio.sleep(3.0)
        try:
            params = {
                "search_query": f"cat:{category}",
                "start": 0,
                "max_results": 50,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
            }
            for attempt in range(3):
                resp = await client.get(
                    f"{_ARXIV_BASE}?{urlencode(params)}", timeout=30.0
                )
                if resp.status_code == 429:
                    await asyncio.sleep(10 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    break
                root = ET.fromstring(resp.text)
                for entry in root.findall("atom:entry", _NS):
                    p = _parse_arxiv_entry(entry, cutoff)
                    if p:
                        papers.append(p)
                break
        except Exception as exc:
            logger.warning("arXiv papers fetch failed for %s: %s", category, exc)

    return papers


async def _fetch_s2(
    client: httpx.AsyncClient, cutoff: datetime, api_key: str
) -> list[ScoredPaper]:
    papers: list[ScoredPaper] = []
    headers = {"x-api-key": api_key} if api_key else {}
    cutoff_str = cutoff.strftime("%Y-%m-%d")

    for i, query in enumerate(_S2_QUERIES):
        if i > 0:
            await asyncio.sleep(2.0)
        try:
            for attempt in range(2):
                resp = await client.get(
                    f"{_S2_BASE}/paper/search",
                    params={
                        "query": query,
                        "fields": _S2_PAPER_FIELDS,
                        "limit": 50,
                        "publicationDateOrYear": f"{cutoff_str}:",
                    },
                    headers=headers,
                    timeout=20.0,
                )
                if resp.status_code == 429:
                    await asyncio.sleep(15 * (attempt + 1))
                    continue
                if resp.status_code not in (200, 400):
                    resp.raise_for_status()
                if resp.status_code == 400:
                    break
                for item in resp.json().get("data", []):
                    p = _parse_s2_paper(item, cutoff)
                    if p:
                        papers.append(p)
                break
        except Exception as exc:
            logger.warning("S2 papers fetch failed [%.50s]: %s", query, exc)

    return papers


def _parse_arxiv_entry(entry: ET.Element, cutoff: datetime) -> ScoredPaper | None:
    title_el = entry.find("atom:title", _NS)
    summary_el = entry.find("atom:summary", _NS)
    id_el = entry.find("atom:id", _NS)
    pub_el = entry.find("atom:published", _NS)

    if title_el is None or id_el is None:
        return None

    title = (title_el.text or "").strip()
    abstract = (summary_el.text or "").strip() if summary_el is not None else ""
    arxiv_url = (id_el.text or "").strip()
    arxiv_id = arxiv_url.split("/abs/")[-1] if "/abs/" in arxiv_url else arxiv_url

    published = datetime.now(timezone.utc)
    if pub_el is not None and pub_el.text:
        try:
            published = datetime.fromisoformat(pub_el.text.replace("Z", "+00:00"))
        except ValueError:
            pass

    if published < cutoff:
        return None

    authors: list[str] = []
    company_affiliations: list[str] = []
    for author in entry.findall("atom:author", _NS):
        name_el = author.find("atom:name", _NS)
        if name_el is not None and name_el.text:
            authors.append(name_el.text.strip())
        aff_el = author.find("arxiv:affiliation", _NS)
        if aff_el is not None and aff_el.text:
            aff = aff_el.text.strip()
            if _COMPANY_RE.search(aff) and not _ACADEMIC_RE.search(aff):
                company_affiliations.append(aff)

    return score_paper(
        title=title,
        abstract=abstract,
        authors=authors,
        company_affiliations=company_affiliations,
        published_date=published,
        source_url=arxiv_url,
        source="arxiv",
        paper_id=arxiv_id,
    )


def _parse_s2_paper(item: dict, cutoff: datetime) -> ScoredPaper | None:
    title = item.get("title") or ""
    abstract = item.get("abstract") or ""
    pub_date_str = item.get("publicationDate") or ""

    if not title:
        return None

    published = datetime.now(timezone.utc)
    if pub_date_str:
        try:
            published = datetime.fromisoformat(pub_date_str).replace(tzinfo=timezone.utc)
        except ValueError:
            pass

    if published < cutoff:
        return None

    authors: list[str] = []
    company_affiliations: list[str] = []
    for author in item.get("authors") or []:
        name = author.get("name", "")
        if name:
            authors.append(name)
        for aff in author.get("affiliations") or []:
            if aff and _COMPANY_RE.search(aff) and not _ACADEMIC_RE.search(aff):
                company_affiliations.append(aff)

    external_ids = item.get("externalIds") or {}
    if external_ids.get("ArXiv"):
        source_url = f"https://arxiv.org/abs/{external_ids['ArXiv']}"
        paper_id = external_ids["ArXiv"]
    elif external_ids.get("DOI"):
        source_url = f"https://doi.org/{external_ids['DOI']}"
        paper_id = external_ids["DOI"]
    else:
        paper_id = item.get("paperId", "")
        source_url = f"https://www.semanticscholar.org/paper/{paper_id}"

    return score_paper(
        title=title,
        abstract=abstract,
        authors=authors,
        company_affiliations=company_affiliations,
        published_date=published,
        source_url=source_url,
        source="semantic_scholar",
        paper_id=paper_id,
    )
