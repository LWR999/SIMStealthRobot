"""LLM evaluation pass for research papers using Claude Haiku.

Replaces keyword-only scoring with a structured LLM assessment covering
compute intensity, AWS alignment, and commercialisation propensity.
Falls back to keyword scores if ANTHROPIC_API_KEY is not set.

Note: The eval set (20 ground-truth papers) will improve prompt calibration
when ready, but LLM scoring is already far better than keyword matching alone.
"""
from __future__ import annotations

import json
import logging
import os
import re

logger = logging.getLogger(__name__)

_PROMPT_TEMPLATE = """You are evaluating a research paper to determine whether it is likely to lead to a compute-intensive AI startup — specifically one that would need serious cloud infrastructure (AWS relevance).

Paper title: {title}

Abstract: {abstract}

Authors/affiliations: {affiliations}

Evaluate the paper and respond with a JSON object only (no prose, no markdown):

{{
  "compute_intensity": "high or medium or low",
  "compute_profile": "one sentence: what infrastructure would this work imply at production scale",
  "deployment_orientation": true or false,
  "real_world_problem": true or false,
  "aws_alignment": "training or inference or vertical_ai or physical_ai or none",
  "commercialisation_propensity": "high or medium or low",
  "commercialisation_reasoning": "2-3 sentences on why this might be commercialised and who would do it",
  "watch_score": 0.0 to 1.0,
  "digest_summary": "3 sentences suitable for a morning briefing: what the paper does, why it matters commercially, what infrastructure it needs"
}}

Definitions:
- compute_intensity: does this work require serious GPU/TPU infrastructure at scale?
- deployment_orientation: does the paper solve a real deployment problem, not just academic benchmarks?
- aws_alignment training: large-scale model training, fine-tuning pipelines, distributed compute
- aws_alignment inference: serving, latency optimisation, edge deployment, model compression
- aws_alignment vertical_ai: domain-specific AI (drug discovery, climate, finance, healthcare)
- aws_alignment physical_ai: robotics, autonomous systems, embodied AI
- commercialisation_propensity: high = team likely to spin out; medium = possible; low = unlikely
- watch_score: 0.9+ = must watch, 0.7-0.9 = high interest, 0.5-0.7 = monitor, <0.5 = low priority"""


def evaluate_papers(papers_data: list[dict]) -> list[dict]:
    """
    Synchronous wrapper — called from async context via asyncio.to_thread or directly.
    papers_data: list of {title, abstract, affiliations_str}
    Returns list of evaluation dicts (or None entries on failure).
    """
    api_key = os.getenv("ANTHROPIC_API_KEY", "")
    if not api_key:
        logger.info("ANTHROPIC_API_KEY not set — skipping LLM paper evaluation")
        return [None] * len(papers_data)

    try:
        import anthropic
    except ImportError:
        logger.warning("anthropic package not available — skipping LLM paper evaluation")
        return [None] * len(papers_data)

    client = anthropic.Anthropic(api_key=api_key)
    results: list[dict | None] = []

    for paper in papers_data:
        try:
            prompt = _PROMPT_TEMPLATE.format(
                title=paper["title"],
                abstract=paper["abstract"][:600],
                affiliations=", ".join(paper.get("affiliations", [])) or "not specified",
            )
            message = client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=512,
                messages=[{"role": "user", "content": prompt}],
            )
            raw = message.content[0].text.strip()
            # Strip markdown code fences if present
            raw = re.sub(r"^```(?:json)?\s*", "", raw)
            raw = re.sub(r"\s*```$", "", raw)
            result = json.loads(raw)
            results.append(result)
        except Exception as exc:
            logger.warning("LLM paper eval failed for %r: %s", paper.get("title", "?")[:60], exc)
            results.append(None)

    logger.info("LLM paper eval: %d/%d succeeded", sum(1 for r in results if r), len(results))
    return results
