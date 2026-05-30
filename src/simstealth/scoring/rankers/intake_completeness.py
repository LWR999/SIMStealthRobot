"""Intake completeness ranker and intake draft builder.

Builds the structured intake draft (mapping to the AWS Early Discovery/Stealth
Intake Form) and scores how complete it is.
"""
from __future__ import annotations

import re

from simstealth.config.models import AppConfig
from simstealth.entity.model import (
    FeatureVector,
    IntakeField,
    IntakeFieldStatus,
    StartupCandidate,
)


class IntakeCompletenessRanker:
    def score(
        self,
        candidate: StartupCandidate,
        fv: FeatureVector,
        config: AppConfig,
    ) -> tuple[float, dict[str, IntakeField]]:
        """Returns (completeness_score 0–1, intake_draft dict)."""
        alias = config.policy.intake.amazon_alias
        draft = _build_draft(candidate, fv, alias)

        required = config.scoring.rankers.intake_completeness.required_fields
        cw = config.scoring.rankers.intake_completeness.confirmed_weight
        iw = config.scoring.rankers.intake_completeness.inferred_weight

        total = 0.0
        for field_name in required:
            field = draft.get(field_name)
            if field is None:
                continue
            if field.status == IntakeFieldStatus.confirmed:
                total += cw
            elif field.status == IntakeFieldStatus.inferred:
                total += iw

        score = total / max(len(required), 1)
        return max(0.0, min(1.0, score)), draft


def _build_draft(
    candidate: StartupCandidate, fv: FeatureVector, amazon_alias: str
) -> dict[str, IntakeField]:
    C = IntakeFieldStatus.confirmed
    I = IntakeFieldStatus.inferred
    M = IntakeFieldStatus.missing
    NHJ = IntakeFieldStatus.needs_human_judgment

    def field(value, status) -> IntakeField:
        return IntakeField(value=value, status=status)

    # ── Startup name ─────────────────────────────────────────────────────────
    startup_name = field(candidate.name, C)

    # ── Location ─────────────────────────────────────────────────────────────
    location = candidate.location or fv.llm_inferred_location
    location_status = C if candidate.location else (I if fv.llm_inferred_location else M)
    startup_location = field(location, location_status)

    # ── Vertical ─────────────────────────────────────────────────────────────
    vertical = candidate.vertical or fv.llm_inferred_vertical
    vertical_status = C if candidate.vertical else (I if fv.llm_inferred_vertical else M)
    startup_vertical = field(vertical, vertical_status)

    # ── Investors ─────────────────────────────────────────────────────────────
    investor_names = [m.firm_name for m in candidate.firm_matches] if candidate.firm_matches else []
    raw_investors = _extract_investors_from_evidence(candidate)
    all_investors = list(dict.fromkeys(investor_names + raw_investors))  # deduplicate, preserve order
    if all_investors:
        investors = field(", ".join(all_investors[:5]), I if not investor_names else C)
    else:
        investors = field(None, M)

    # ── Round type ────────────────────────────────────────────────────────────
    round_type_val = _extract_round_type(candidate)
    round_type_status = I if round_type_val else M
    if fv.llm_inferred_stage:
        round_type_val = fv.llm_inferred_stage
        round_type_status = I
    round_type = field(round_type_val, round_type_status)

    # ── Funding amount ────────────────────────────────────────────────────────
    funding_val = None
    if fv.funding_amount_usd:
        funding_val = f"${fv.funding_amount_usd / 1_000_000:.1f}M"
    # Also check raw_metadata
    if not funding_val:
        for ev in candidate.evidence:
            amt = ev.raw_metadata.get("funding_amount_usd")
            if amt:
                funding_val = f"${float(amt) / 1_000_000:.1f}M"
                break
    funding_amount = field(funding_val, I if funding_val else M)

    # ── Founder type ─────────────────────────────────────────────────────────
    founder_type_val = fv.llm_inferred_founder_type or _infer_founder_type(candidate)
    founder_type = field(founder_type_val, I if founder_type_val else M)

    return {
        # Submission metadata
        "submission_type": field("Early Discovery", C),
        "amazon_alias": field(amazon_alias or None, C if amazon_alias else M),
        "discovery_stage": field("Stealth / Pre-announcement", C),
        "source_of_information": field("SIMStealthRobot automated sourcing", C),
        "how_discovered": field(_how_discovered(candidate), C),

        # Startup details
        "sfdc_id": field(None, M),
        "startup_name": startup_name,
        "startup_location": startup_location,
        "startup_vertical": startup_vertical,
        "new_startup_vs_round": field("New startup", I),
        "net_new_vs_sfdc": field(None, NHJ),
        "founder_type": founder_type,
        "needs_genai_territory_move": field(None, NHJ),
        "investors": investors,
        "round_type": round_type,
        "funding_amount": funding_amount,
        "additional_comments": field(fv.llm_reasoning_notes or None, I if fv.llm_reasoning_notes else M),

        # Next steps
        "introduced_to_sales": field("No", C),
        "confidentiality_flag": field(None, NHJ),
        "sup_segment": field(None, NHJ),
    }


def _extract_investors_from_evidence(candidate: StartupCandidate) -> list[str]:
    text = candidate.all_text()
    # Look for patterns like "backed by X", "led by X", "X invested"
    patterns = [
        r"(?:led by|backed by|investment from|raised from|from)\s+([A-Z][A-Za-z\s&]+?)(?:\s+and|\s*[,\.\n]|$)",
        r"([A-Z][A-Za-z\s&]+?)\s+(?:led|backed|invested|participated)",
    ]
    found: list[str] = []
    for pattern in patterns:
        for m in re.finditer(pattern, candidate.all_text(), re.IGNORECASE):
            name = m.group(1).strip()
            if 3 < len(name) < 50:
                found.append(name)
    return found[:3]


def _extract_round_type(candidate: StartupCandidate) -> str | None:
    text = candidate.all_text()
    for keyword in ["pre-seed", "pre seed", "seed", "series a", "series b", "angel", "bridge"]:
        if keyword in text:
            return keyword.replace(" ", "_")
    return None


def _infer_founder_type(candidate: StartupCandidate) -> str | None:
    text = candidate.all_text()
    if any(kw in text for kw in ["phd", "professor", "dr.", "postdoc", "spinout", "university"]):
        return "academic"
    if any(kw in text for kw in ["previously founded", "serial entrepreneur", "second company"]):
        return "serial"
    if any(kw in text for kw in ["ex-", "former", "previously at", "alumni"]):
        return "corporate_spinout"
    return None


def _how_discovered(candidate: StartupCandidate) -> str:
    source_names = list({ev.source_name for ev in candidate.evidence})
    return f"Automated sourcing via: {', '.join(source_names[:3])}"
