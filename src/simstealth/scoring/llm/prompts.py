"""Structured prompt templates for LLM feature extraction.

All prompts are designed to return a single JSON object. The schema is
explicit and bounded so the LLM cannot drift into free-form reasoning.
"""
from __future__ import annotations

from simstealth.entity.model import StartupCandidate

_ENRICHMENT_TEMPLATE = """\
You are a venture capital analyst assistant. Given evidence snippets about a company, \
extract structured signals. Return ONLY valid JSON — no explanation, no markdown.

Company name: {name}

Evidence:
{evidence}

Return a JSON object with exactly these fields:
{{
  "spinout_signal": <float 0.0–1.0: confidence this company originated from a university/lab>,
  "founder_pedigree_signal": <float 0.0–1.0: strength of academic or research background in founders>,
  "stealth_signal": <float 0.0–1.0: signs the company is intentionally operating at low public visibility>,
  "reasoning_notes": "<one sentence summarising the key signal>",
  "inferred_vertical": "<primary vertical or null, e.g. 'AI/ML Model Training', 'Physical AI / Robotics'>",
  "inferred_founder_type": "<one of: academic, serial, first_time, corporate_spinout, or null>",
  "inferred_stage": "<one of: pre_seed, seed, series_a, series_b_plus, unknown>",
  "inferred_location": "<city and country if determinable, or null>",
  "why_now": "<one sentence: what makes this company timely right now, or null>",
  "thesis": "<one line description of what this company does, or null>"
}}

Rules:
- All float fields must be between 0.0 and 1.0
- Use null (not empty string) for unknown string fields
- Base everything strictly on the evidence provided — do not hallucinate facts
- If evidence is insufficient for a field, use 0.0 for floats and null for strings
"""


def build_enrichment_prompt(candidate: StartupCandidate) -> str:
    evidence_text = "\n".join(
        f"[{i+1}] ({ev.source_name}) {ev.snippet}"
        for i, ev in enumerate(candidate.evidence[:5])  # Cap at 5 snippets to control token cost
    )
    return _ENRICHMENT_TEMPLATE.format(
        name=candidate.name,
        evidence=evidence_text,
    )
