"""Data model for the Research Papers To Watch section."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

AWSAlignment = Literal["training", "inference", "vertical_ai", "physical_ai", "none"]
ComputeIntensity = Literal["high", "medium", "low"]


@dataclass
class ScoredPaper:
    title: str
    abstract: str
    authors: list[str]
    company_affiliations: list[str]  # company-like author affiliations
    source_url: str                  # arXiv abs URL or DOI
    published_date: datetime
    watch_score: float               # 0–1 combined ranking score
    compute_intensity: ComputeIntensity
    compute_profile: str             # one-line description of implied infra
    industry_relevance: str          # which verticals
    aws_alignment: AWSAlignment
    source: str                      # "arxiv" or "semantic_scholar"
    paper_id: str = ""               # arXiv ID or S2 paperId for dedup
    llm_evaluated: bool = False
    digest_summary: str = ""         # LLM-generated 3-sentence briefing
    commercialisation_reasoning: str = ""
