"""Scoring engine. Orchestrates feature extraction, LLM enrichment, and all rankers."""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timezone

from simstealth.config.models import AppConfig
from simstealth.entity.model import (
    FeatureVector,
    FirmMatch,
    IntakeReadiness,
    ReportSection,
    ReportingAdvantage,
    RunMetadata,
    ScoredStartup,
    SourceClass,
    StartupCandidate,
)
from simstealth.scoring.rankers.action_priority import ActionPriorityRanker, _best_reporting_advantage
from simstealth.scoring.rankers.intake_completeness import IntakeCompletenessRanker
from simstealth.scoring.rankers.research_led import ResearchLedRanker
from simstealth.scoring.rankers.uk_vc import UKVCRanker

logger = logging.getLogger(__name__)

_TIER_MATCH_SCORES = {
    "T1_strategic": 1.0,
    "T1_covered": 0.9,
    "T2_deeptech": 0.6,
    "T2_covered": 0.5,
}

_STAGE_KEYWORDS = {
    "pre-seed": 1.0, "pre seed": 1.0, "pre_seed": 1.0,
    "seed": 0.95, "angel": 0.9,
    "raising": 0.75, "stealth": 0.75, "undisclosed": 0.70,
    "series a": 0.65, "series_a": 0.65,
}

_STEALTH_KEYWORDS = [
    "stealth", "in stealth", "operating quietly", "undisclosed",
    "no public website", "dark company", "pre-announcement", "not yet announced",
    "operating in stealth",
]

_PEDIGREE_KEYWORDS = [
    "phd", "ph.d", "professor", "prof.", "dr.", "researcher", "postdoc",
    "research lead", "research scientist", "lab", "institute", "faculty",
]

_SPINOUT_KEYWORDS = [
    "spinout", "spin-out", "spin out", "technology transfer", "tto",
    "university", "imperial college", "oxford", "cambridge", "ucl", "edinburgh",
    "bristol", "manchester", "turing institute", "npl", "deepmind", "openai",
    "lab-origin", "lab origin", "spun out",
]

_COMMERCIAL_KEYWORDS = [
    "pilot", "revenue", "customers", "customer", "launch", "launched",
    "pricing", "series a", "partnership", "commercial", "enterprise", "paying",
]

_FUNDING_PATTERNS = [
    re.compile(r"\$(\d+(?:\.\d+)?)\s*[Mm](?:illion)?"),
    re.compile(r"USD\s*(\d+(?:\.\d+)?)\s*[Mm](?:illion)?", re.IGNORECASE),
    re.compile(r"£(\d+(?:\.\d+)?)\s*[Mm](?:illion)?"),
    re.compile(r"(\d+(?:\.\d+)?)\s*[Mm](?:illion)?\s+(?:seed|raise|funding|round)", re.IGNORECASE),
]
_GBP_TO_USD = 1.27


class ScoringEngine:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._uk_vc = UKVCRanker()
        self._research = ResearchLedRanker()
        self._action = ActionPriorityRanker()
        self._intake = IntakeCompletenessRanker()
        self._llm = self._load_llm()

    def _load_llm(self):
        if not os.getenv("ANTHROPIC_API_KEY"):
            logger.info("ANTHROPIC_API_KEY not set — LLM enrichment disabled, using rule-based scores")
            return None
        try:
            from simstealth.scoring.llm.client import LLMEnricher
            return LLMEnricher()
        except Exception as exc:
            logger.warning("Failed to initialise LLM enricher: %s", exc)
            return None

    def score(self, candidates: list[StartupCandidate]) -> list[ScoredStartup]:
        mode_name = self.config.policy.report.ranking_mode
        mode = self.config.scoring.modes.get(mode_name)
        if not mode:
            raise ValueError(f"Unknown ranking mode: {mode_name}")

        threshold = mode.inclusion_threshold
        max_items = mode.max_items_override or self.config.policy.report.max_items

        # First pass: extract firm matches (needed by feature extractor)
        for candidate in candidates:
            candidate.firm_matches = self._extract_firm_matches(candidate)

        # LLM is only called for candidates that:
        #   1. Score above threshold on at least one population without LLM enrichment, AND
        #   2. Have at least one pre-3P or same-day evidence item
        #      (no point enriching companies we discovered solely from VC portfolio pages,
        #       since they're already post-3P and the LLM can't change that)
        all_scored: list[ScoredStartup] = []
        potential_misses: list[ScoredStartup] = []

        for candidate in candidates:
            fv = self._extract_features(candidate)

            # Pre-score without LLM to gate the LLM call
            uk_vc_pre = self._uk_vc.score(candidate, fv, self.config)
            research_pre = self._research.score(candidate, fv, self.config)

            has_pre_3p_evidence = any(
                e.reporting_advantage.value in ("pre_3p", "same_day_3p")
                for e in candidate.evidence
            )
            llm_eligible = (
                self._llm is not None
                and max(uk_vc_pre, research_pre) >= threshold
                and has_pre_3p_evidence
            )
            if llm_eligible:
                fv = self._llm.enrich(candidate, fv)

            uk_vc_score = self._uk_vc.score(candidate, fv, self.config)
            research_score = self._research.score(candidate, fv, self.config)
            action_score = self._action.score(
                candidate, fv, uk_vc_score, research_score, threshold, self.config
            )
            intake_score, intake_draft = self._intake.score(candidate, fv, self.config)

            # Apply mode threshold — a candidate must qualify for at least one population
            is_uk_vc = uk_vc_score >= threshold
            is_research = research_score >= threshold

            if not is_uk_vc and not is_research:
                # For CH-only (registry) candidates the fallback must be high:
                # a bare registration generates ~0.30 action_priority from
                # pre_3p visibility alone, so 0.50 prevents noise like AEVRA.
                # Publication/web sources (researchers, LinkedIn founders) use
                # the original lower bar — they have genuine pre-3P signal even
                # when their population scores don't reach the threshold.
                is_registry_only = all(
                    e.source_class.value == "registry" for e in candidate.evidence
                )
                fallback_bar = 0.50 if is_registry_only else 0.28
                if action_score < fallback_bar:
                    continue

            # Hard gate: never surface a candidate whose signals all came from
            # public announcements. Requires at least one genuinely pre-3P evidence
            # item (Companies House, arXiv, S2, LinkedIn stealth, grants).
            # Same-day and post-3P only sources = we have no discovery edge.
            has_genuine_pre_3p = any(
                e.reporting_advantage.value == "pre_3p"
                for e in candidate.evidence
            )
            if not has_genuine_pre_3p:
                # Route to potential_miss if we have a firm match + same_day signal:
                # this was a real deal by a tracked firm that we didn't catch early.
                has_same_day = any(
                    e.reporting_advantage.value == "same_day_3p"
                    for e in candidate.evidence
                )
                if candidate.firm_matches and has_same_day and len(potential_misses) < 5:
                    potential_misses.append(ScoredStartup(
                        candidate=candidate,
                        feature_vector=fv,
                        uk_vc_score=uk_vc_score,
                        research_led_score=research_score,
                        action_priority_score=action_score,
                        intake_completeness_score=intake_score,
                        intake_readiness=IntakeReadiness.watch_only,
                        reporting_advantage=_best_reporting_advantage(candidate),
                        section=ReportSection.potential_miss,
                        intake_draft={},
                    ))
                continue

            section = self._classify_section(is_uk_vc, is_research)
            intake_readiness = self._classify_intake_readiness(intake_score)
            reporting_advantage = _best_reporting_advantage(candidate)

            all_scored.append(ScoredStartup(
                candidate=candidate,
                feature_vector=fv,
                uk_vc_score=uk_vc_score,
                research_led_score=research_score,
                action_priority_score=action_score,
                intake_completeness_score=intake_score,
                intake_readiness=intake_readiness,
                reporting_advantage=reporting_advantage,
                section=section,
                intake_draft=intake_draft,
            ))

        all_scored.sort(key=lambda s: s.action_priority_score, reverse=True)
        result = all_scored[:max_items]

        # Append potential misses after the ranked list (not counted in max_items)
        if potential_misses:
            logger.info(
                "%d potential miss(es) detected — tracked firm deals with no pre-3P signal",
                len(potential_misses),
            )
        result = result + potential_misses

        logger.info(
            "Scoring complete: %d candidates → %d surfaced, %d potential misses (mode=%s, threshold=%.2f)",
            len(candidates), len(all_scored[:max_items]), len(potential_misses), mode_name, threshold,
        )
        return result

    # ── Feature extraction ────────────────────────────────────────────────────

    def _extract_features(self, candidate: StartupCandidate) -> FeatureVector:
        fv = FeatureVector()
        # Include the company name itself — for CH candidates the name IS the signal
        # ("NeuroSynth AI Ltd" has no keywords in its sparse snippet)
        text = candidate.name + " " + candidate.all_text()

        fv.firm_tier_match = self._score_firm_tier_match(candidate)
        fv.matched_firm_tier = (
            candidate.best_firm_match().firm_tier if candidate.firm_matches else None
        )
        fv.matched_firm_names = [m.firm_name for m in candidate.firm_matches]

        fv.geography_match = self._score_geography(candidate)
        fv.stage_proxy = self._score_stage_proxy(text, candidate)
        fv.stealth_signals = self._score_stealth(text)
        fv.theme_relevance_uk_vc = self._score_theme_relevance(text)

        fv.founder_pedigree = self._score_pedigree(text)
        fv.spinout_signals = self._score_spinout(text)
        fv.patent_publication_links = self._score_publications(candidate)
        fv.theme_depth = self._score_theme_depth(text)
        fv.commercialization_signals = self._score_commercialization(text)

        fv.funding_amount_usd = self._extract_funding(candidate)
        if fv.funding_amount_usd:
            threshold = self.config.policy.alerts.large_seed_threshold_usd
            fv.is_large_seed = fv.funding_amount_usd >= threshold

        return fv

    def _score_firm_tier_match(self, candidate: StartupCandidate) -> float:
        if not candidate.firm_matches:
            return 0.0
        best = candidate.best_firm_match()
        tier_base = _TIER_MATCH_SCORES.get(best.firm_tier, 0.3)
        return tier_base * best.match_confidence

    def _score_geography(self, candidate: StartupCandidate) -> float:
        location = (candidate.location or "").lower()
        if not location:
            # Check evidence metadata
            for ev in candidate.evidence:
                loc = ev.raw_metadata.get("location", "")
                if loc:
                    location = loc.lower()
                    break

        prefs = self.config.themes.geography_preferences
        if any(geo.lower() in location for geo in prefs.primary):
            return 1.0
        if any(geo.lower() in location for geo in prefs.secondary):
            return 0.5
        # If T1 firm matches and they invest globally, geography matters less
        if candidate.has_tier1_match():
            return 0.4
        return 0.2

    def _score_stage_proxy(self, text: str, candidate: "StartupCandidate | None" = None) -> float:
        best = 0.0
        for keyword, value in _STAGE_KEYWORDS.items():
            if keyword in text:
                best = max(best, value)
        if best > 0:
            return best

        # CH companies incorporated < 30 days ago are definitionally pre-seed —
        # BUT only apply the boost when there's also a theme signal. Without one
        # we'd surface every generic IT consultancy that registered this month.
        has_theme_signal = any(
            kw in text
            for kw in self.config.themes.all_keywords()
        )
        if candidate is not None and has_theme_signal:
            for ev in candidate.evidence:
                if ev.source_class.value == "registry":
                    created = ev.raw_metadata.get("date_of_creation", "")
                    if created:
                        try:
                            from datetime import date
                            inc_date = date.fromisoformat(created)
                            days_old = (date.today() - inc_date).days
                            if days_old <= 30:
                                return 0.90
                            if days_old <= 90:
                                return 0.80
                        except ValueError:
                            pass

        return 0.3  # Default: assume early stage if unknown

    def _score_stealth(self, text: str) -> float:
        hits = sum(1 for kw in _STEALTH_KEYWORDS if kw in text)
        return min(1.0, hits * 0.35)

    def _score_theme_relevance(self, text: str) -> float:
        best = 0.0
        for theme in self.config.themes.themes_by_priority():
            matches = sum(1 for kw in theme.keywords if kw.lower() in text)
            if matches > 0:
                priority_weight = max(0.3, 1.0 - (theme.priority - 1) * 0.2)
                density = min(1.0, matches / max(len(theme.keywords), 1) * 5)
                theme_score = density * priority_weight
                best = max(best, theme_score)
        return best

    def _score_pedigree(self, text: str) -> float:
        hits = sum(1 for kw in _PEDIGREE_KEYWORDS if kw in text)
        return min(1.0, hits * 0.2)

    def _score_spinout(self, text: str) -> float:
        hits = sum(1 for kw in _SPINOUT_KEYWORDS if kw in text)
        return min(1.0, hits * 0.18)

    def _score_publications(self, candidate: StartupCandidate) -> float:
        has_arxiv = any(e.source_class == SourceClass.publication for e in candidate.evidence)
        has_patent = any(
            e.source_class == SourceClass.patent
            or "patent" in e.snippet.lower()
            for e in candidate.evidence
        )
        if has_arxiv and has_patent:
            return 1.0
        if has_arxiv:
            return 0.7
        if has_patent:
            return 0.8
        return 0.0

    def _score_theme_depth(self, text: str) -> float:
        total = sum(
            sum(1 for kw in theme.keywords if kw.lower() in text)
            for theme in self.config.themes.themes
            if theme.priority <= 3
        )
        return min(1.0, total * 0.08)

    def _score_commercialization(self, text: str) -> float:
        hits = sum(1 for kw in _COMMERCIAL_KEYWORDS if kw in text)
        return min(1.0, hits * 0.18)

    def _extract_funding(self, candidate: StartupCandidate) -> float | None:
        # Check raw metadata first (most reliable)
        for ev in candidate.evidence:
            amt = ev.raw_metadata.get("funding_amount_usd")
            if amt:
                return float(amt)

        text = candidate.all_text()
        for pattern in _FUNDING_PATTERNS:
            m = pattern.search(text)
            if m:
                amount_m = float(m.group(1)) * 1_000_000
                # If the pattern matched GBP (£), convert
                if "£" in pattern.pattern:
                    amount_m *= _GBP_TO_USD
                return amount_m
        return None

    def _extract_firm_matches(self, candidate: StartupCandidate) -> list[FirmMatch]:
        text = candidate.all_text()
        url_text = " ".join(e.source_url.lower() for e in candidate.evidence)
        combined = text + " " + url_text
        matches: list[FirmMatch] = []

        for tier_id, firm in self.config.firms.all_firms():
            names_to_check = [firm.name.lower()] + [a.lower() for a in firm.aliases]
            for name in names_to_check:
                if name in combined:
                    basis = "evidence_mention" if name in text else "url_mention"
                    confidence = 0.85 if name in text else 0.6
                    matches.append(FirmMatch(
                        firm_name=firm.name,
                        firm_tier=tier_id,
                        match_confidence=confidence,
                        match_basis=basis,
                    ))
                    break

        return matches

    # ── Classification helpers ────────────────────────────────────────────────

    def _classify_section(self, is_uk_vc: bool, is_research: bool) -> ReportSection:
        if is_uk_vc and is_research:
            return ReportSection.overlap
        if is_uk_vc:
            return ReportSection.uk_vc
        return ReportSection.research_led

    def _classify_intake_readiness(self, score: float) -> IntakeReadiness:
        t = self.config.policy.intake.readiness_thresholds
        if score >= t.intake_ready:
            return IntakeReadiness.intake_ready
        if score >= t.report_ready:
            return IntakeReadiness.report_ready
        return IntakeReadiness.watch_only
