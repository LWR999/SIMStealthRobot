"""Hard filter and keyword scoring for research papers.

Implements Phase 2 of the Research-to-Founder pipeline spec.
No LLM — keyword-based scoring only until the 20-paper eval set is ready.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from simstealth.papers.model import AWSAlignment, ComputeIntensity, ScoredPaper

# ── Hard filter keywords ──────────────────────────────────────────────────────

_COMPUTE_KEYWORDS: list[str] = [
    "training", "fine-tuning", "finetuning", "pre-training", "pretraining",
    "inference", "deployment", "serving", "throughput", "latency",
    "scaling", "cuda", "gpu", "tpu", "distributed", "edge deployment",
    "real-time", "quantization", "tensorrt", "model compression",
    "memory bandwidth", "flops", "compute budget",
]

_DOMAIN_KEYWORDS: list[str] = [
    "robotics", "autonomous", "physical ai", "embodied", "vision-language-action",
    "vla", "manipulation", "legged robot", "vertical ai", "drug discovery",
    "molecular", "protein", "genomics", "clinical", "climate model",
    "weather model", "financial model", "fraud detection", "autonomous driving",
    "humanoid", "dexterous",
]

# Discard if these appear — survey/review papers, pure theory
_DISCARD_PATTERNS: list[re.Pattern] = [
    re.compile(r"\b(survey|review|overview|tutorial|position paper)\b", re.I),
    re.compile(r"\b(prove|theorem|lemma|corollary|conjecture|proposition)\b", re.I),
    re.compile(r"\bpurely (theoretical|mathematical|linguistic)\b", re.I),
]

# Must contain at least one of these — paper has experimental results
_EXPERIMENTAL_KEYWORDS: list[str] = [
    "experiment", "evaluation", "benchmark", "dataset", "results show",
    "we evaluate", "we train", "we deploy", "performance", "accuracy",
    "we demonstrate", "we present", "outperform",
]

# ── AWS alignment mapping ─────────────────────────────────────────────────────

_AWS_TRAINING_KEYWORDS: list[str] = [
    "training", "pre-training", "pretraining", "fine-tuning", "finetuning",
    "distributed training", "gradient", "cuda", "tpu", "gpu cluster",
    "scaling law", "compute budget", "flops",
]
_AWS_INFERENCE_KEYWORDS: list[str] = [
    "inference", "serving", "latency", "throughput", "tensorrt",
    "quantization", "model compression", "edge deployment", "real-time",
    "deployment", "memory bandwidth",
]
_AWS_VERTICAL_KEYWORDS: list[str] = [
    "drug discovery", "molecular", "protein folding", "genomics", "clinical",
    "medical", "healthcare", "climate", "weather", "financial", "fraud",
    "manufacturing", "supply chain",
]
_AWS_PHYSICAL_KEYWORDS: list[str] = [
    "robotics", "embodied", "physical ai", "manipulation", "humanoid",
    "legged", "autonomous vehicle", "dexterous", "vision-language-action",
    "vla", "sim-to-real",
]


def passes_hard_filter(title: str, abstract: str) -> bool:
    """Return True if the paper should proceed to scoring."""
    text = (title + " " + abstract).lower()

    for pat in _DISCARD_PATTERNS:
        if pat.search(text):
            return False

    has_compute = any(kw in text for kw in _COMPUTE_KEYWORDS)
    has_domain = any(kw in text for kw in _DOMAIN_KEYWORDS)
    if not (has_compute or has_domain):
        return False

    has_experimental = any(kw in text for kw in _EXPERIMENTAL_KEYWORDS)
    return has_experimental


def score_paper(
    title: str,
    abstract: str,
    authors: list[str],
    company_affiliations: list[str],
    published_date: datetime,
    source_url: str,
    source: str,
    paper_id: str = "",
) -> ScoredPaper | None:
    """Score a paper. Returns None if it fails the hard filter."""
    if not passes_hard_filter(title, abstract):
        return None

    text = (title + " " + abstract).lower()

    # Compute intensity score
    compute_hits = sum(1 for kw in _COMPUTE_KEYWORDS if kw in text)
    compute_score = min(compute_hits / 5, 1.0)

    # Domain score
    domain_hits = sum(1 for kw in _DOMAIN_KEYWORDS if kw in text)
    domain_score = min(domain_hits / 3, 1.0)

    # Industry affiliation bonus
    aff_score = 0.3 if company_affiliations else 0.0

    # Recency bonus — papers from last 30 days score higher
    days_old = (datetime.now(timezone.utc) - published_date).days
    recency_score = max(0.0, 1.0 - days_old / 180)

    watch_score = (
        0.40 * compute_score
        + 0.25 * domain_score
        + 0.20 * aff_score
        + 0.15 * recency_score
    )

    # Compute intensity label
    if compute_score >= 0.6:
        intensity: ComputeIntensity = "high"
    elif compute_score >= 0.3:
        intensity = "medium"
    else:
        intensity = "low"

    # AWS alignment
    aws: AWSAlignment = _aws_alignment(text)

    # Human-readable compute profile
    compute_profile = _describe_compute(text)
    industry_relevance = _describe_domain(text)

    return ScoredPaper(
        title=title,
        abstract=abstract[:400],
        authors=authors[:5],
        company_affiliations=company_affiliations,
        source_url=source_url,
        published_date=published_date,
        watch_score=round(watch_score, 3),
        compute_intensity=intensity,
        compute_profile=compute_profile,
        industry_relevance=industry_relevance,
        aws_alignment=aws,
        source=source,
        paper_id=paper_id,
    )


def _aws_alignment(text: str) -> AWSAlignment:
    scores = {
        "training": sum(1 for kw in _AWS_TRAINING_KEYWORDS if kw in text),
        "inference": sum(1 for kw in _AWS_INFERENCE_KEYWORDS if kw in text),
        "vertical_ai": sum(1 for kw in _AWS_VERTICAL_KEYWORDS if kw in text),
        "physical_ai": sum(1 for kw in _AWS_PHYSICAL_KEYWORDS if kw in text),
    }
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else "none"


def _describe_compute(text: str) -> str:
    parts: list[str] = []
    if any(k in text for k in ["distributed", "gpu cluster", "multi-node"]):
        parts.append("distributed multi-GPU")
    if any(k in text for k in ["training", "pre-training"]):
        parts.append("large-scale training")
    if any(k in text for k in ["inference", "serving", "deployment"]):
        parts.append("production inference")
    if any(k in text for k in ["edge", "real-time", "latency"]):
        parts.append("edge/low-latency")
    return ", ".join(parts) if parts else "general compute"


def _describe_domain(text: str) -> str:
    domains: list[str] = []
    if any(k in text for k in ["robotics", "embodied", "manipulation", "humanoid"]):
        domains.append("Physical AI / Robotics")
    if any(k in text for k in ["drug discovery", "molecular", "protein", "genomics", "clinical"]):
        domains.append("Life Sciences")
    if any(k in text for k in ["autonomous", "self-driving", "autonomous vehicle"]):
        domains.append("Autonomous Systems")
    if any(k in text for k in ["financial", "fraud", "trading"]):
        domains.append("FinTech")
    if any(k in text for k in ["climate", "weather", "energy"]):
        domains.append("Climate / Energy")
    if any(k in text for k in ["vertical ai", "enterprise", "deployment", "production"]):
        domains.append("Enterprise AI")
    return ", ".join(domains) if domains else "General AI/ML"
