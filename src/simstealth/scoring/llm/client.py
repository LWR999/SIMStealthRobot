"""Anthropic Claude API wrapper for constrained scoring enrichment.

The LLM is used for qualitative feature extraction only — not for final scores.
All calls use structured JSON prompts. If the API is unavailable or returns
unparseable output, the system logs a warning and falls back to rule-based values.
"""
from __future__ import annotations

import json
import logging
import os

import anthropic
from pydantic import BaseModel, Field, ValidationError

from simstealth.entity.model import FeatureVector, StartupCandidate
from simstealth.scoring.llm.prompts import build_enrichment_prompt

logger = logging.getLogger(__name__)

_MODEL = "claude-haiku-4-5-20251001"  # Fast + cheap for daily batch scoring
_MAX_TOKENS = 512


class LLMEnrichmentResult(BaseModel):
    spinout_signal: float = Field(ge=0.0, le=1.0)
    founder_pedigree_signal: float = Field(ge=0.0, le=1.0)
    stealth_signal: float = Field(ge=0.0, le=1.0)
    reasoning_notes: str = ""
    inferred_vertical: str | None = None
    inferred_founder_type: str | None = None
    inferred_stage: str | None = None
    inferred_location: str | None = None
    why_now: str | None = None
    thesis: str | None = None


class LLMEnricher:
    def __init__(self) -> None:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if not api_key:
            raise EnvironmentError("ANTHROPIC_API_KEY is not set")
        self._client = anthropic.Anthropic(api_key=api_key)

    def enrich(self, candidate: StartupCandidate, fv: FeatureVector) -> FeatureVector:
        """Enrich the FeatureVector with LLM-derived qualitative signals.

        Returns the same FeatureVector (mutated in place) on success.
        Returns it unchanged on any failure, so scoring can still proceed.
        """
        # Only call LLM if there's enough evidence to reason about
        combined_length = sum(len(e.snippet) for e in candidate.evidence)
        if combined_length < 50:
            logger.debug("Skipping LLM for %s — insufficient evidence", candidate.name)
            return fv

        prompt = build_enrichment_prompt(candidate)

        try:
            message = self._client.messages.create(
                model=_MODEL,
                max_tokens=_MAX_TOKENS,
                messages=[{"role": "user", "content": prompt}],
            )
            raw_text = message.content[0].text.strip()
            result = self._parse_response(raw_text)

            fv.llm_spinout_signal = result.spinout_signal
            fv.llm_founder_pedigree_signal = result.founder_pedigree_signal
            fv.llm_stealth_signal = result.stealth_signal
            fv.llm_reasoning_notes = result.reasoning_notes
            fv.llm_inferred_vertical = result.inferred_vertical
            fv.llm_inferred_founder_type = result.inferred_founder_type
            fv.llm_inferred_stage = result.inferred_stage
            fv.llm_inferred_location = result.inferred_location
            fv.llm_why_now = result.why_now
            fv.llm_thesis = result.thesis
            fv.llm_used = True
            logger.debug("LLM enriched %s: %s", candidate.name, result.reasoning_notes)

        except anthropic.APIError as exc:
            logger.warning("LLM API error for %s: %s — using rule-based scores", candidate.name, exc)
        except (json.JSONDecodeError, ValidationError) as exc:
            logger.warning("LLM output parse failed for %s: %s — using rule-based scores", candidate.name, exc)
        except Exception as exc:
            logger.warning("LLM enrichment failed for %s: %s", candidate.name, exc)

        return fv

    def _parse_response(self, text: str) -> LLMEnrichmentResult:
        """Extract JSON from the response, tolerating markdown code fences."""
        import re
        json_match = re.search(r"\{.*\}", text, re.DOTALL)
        if not json_match:
            raise json.JSONDecodeError("No JSON object found", text, 0)
        data = json.loads(json_match.group())
        return LLMEnrichmentResult.model_validate(data)
