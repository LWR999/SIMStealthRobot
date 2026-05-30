"""Ingestion pipeline. Runs all enabled adapters in parallel and returns candidates."""
from __future__ import annotations

import asyncio
import logging

import httpx

from simstealth.config.models import AppConfig
from simstealth.entity.deduplicator import deduplicate
from simstealth.entity.model import RawSignal, StartupCandidate
from simstealth.ingestion.base import SourceAdapter
from simstealth.ingestion.registry import build_registry

logger = logging.getLogger(__name__)


async def run_ingestion(
    config: AppConfig,
) -> tuple[list[StartupCandidate], int, list[RawSignal]]:
    """Run all enabled source adapters in parallel.

    Returns (candidates, total_raw_signals, unseen_portfolio_signals).

    candidates               — deduplicated from discovery sources only
    total_raw_signals        — all signals (discovery + portfolio)
    unseen_portfolio_signals — portfolio signals for companies not in discovery set;
                               caller should check against DB to surface new entrants
    Adapter failures are logged and skipped; they do not abort the pipeline.
    """
    adapters = build_registry(config)

    if not adapters:
        logger.warning("No enabled source adapters found. Check config and API keys.")
        return [], 0

    async with httpx.AsyncClient(timeout=30.0) as client:
        tasks = [_safe_fetch(adapter, config, client) for adapter in adapters]
        results = await asyncio.gather(*tasks)

    # Separate discovery signals (pre-3P sources) from visibility signals (portfolio pages).
    # Portfolio signals only enrich candidates already found via discovery sources.
    from simstealth.entity.model import SourceClass
    discovery_signals: list[RawSignal] = []
    portfolio_signals: list[RawSignal] = []

    for adapter, signals in zip(adapters, results):
        logger.info("  %s → %d signals", adapter.source_id, len(signals))
        for s in signals:
            if s.source_class == SourceClass.portfolio:
                portfolio_signals.append(s)
            else:
                discovery_signals.append(s)

    logger.info(
        "Ingestion complete: %d discovery + %d portfolio signals from %d adapters",
        len(discovery_signals), len(portfolio_signals), len(adapters),
    )

    # Build candidates from discovery signals only
    candidates = deduplicate(discovery_signals)

    # Enrich candidates with portfolio signals: add evidence only if the company
    # name already appears in the discovery set (same entity, now with a firm match)
    portfolio_signals_added, unseen_portfolio = _enrich_with_portfolio(candidates, portfolio_signals)
    logger.info(
        "Deduplication: %d discovery signals → %d candidates "
        "(%d enriched by portfolio, %d unseen portfolio for new-entrant check)",
        len(discovery_signals), len(candidates),
        portfolio_signals_added, len(unseen_portfolio),
    )

    return candidates, len(discovery_signals) + len(portfolio_signals), unseen_portfolio


def _enrich_with_portfolio(
    candidates: list[StartupCandidate], portfolio_signals: list[RawSignal]
) -> tuple[int, list[RawSignal]]:
    """Add portfolio evidence to candidates already found via discovery sources.

    Returns (enriched_count, unseen_signals) where unseen_signals are portfolio
    signals for companies NOT in the discovery set — these are passed to the
    new-entrant check in main.py so same-day announcements are not silently dropped.
    """
    from simstealth.entity.deduplicator import normalize_name
    from simstealth.entity.model import EvidenceItem, Major3PPresence, ReportingAdvantage, SourceClass, SourceVisibility
    from datetime import datetime, timezone
    from uuid import uuid4

    canonical_map = {c.canonical_name: c for c in candidates}
    enriched = 0
    unseen: list[RawSignal] = []

    for sig in portfolio_signals:
        key = normalize_name(sig.startup_name)
        candidate = canonical_map.get(key)
        if candidate is None:
            unseen.append(sig)
            continue

        candidate.evidence.append(EvidenceItem(
            id=uuid4(),
            startup_id=candidate.id,
            snippet=sig.snippet,
            source_url=sig.source_url,
            source_class=SourceClass.portfolio,
            source_name=sig.source_name,
            observed_at=sig.observed_at,
            source_visibility=SourceVisibility.mainstream_public,
            major_3p_presence=Major3PPresence.already_listed,
            reporting_advantage=ReportingAdvantage.post_3p,
            raw_metadata=sig.raw_metadata,
        ))
        enriched += 1

    return enriched, unseen


def surface_new_portfolio_entrants(
    unseen_portfolio: list[RawSignal],
    seen: set[tuple[str, str]],
) -> tuple[list[StartupCandidate], list[tuple[str, str, str, "datetime"]]]:
    """Convert genuinely new portfolio page additions into same_day_3p candidates.

    A signal is "new" if its (firm_name, canonical_name) pair has never been seen
    before in the portfolio_seen table. Returns:
      - new candidates to add to the pipeline
      - entries to persist in portfolio_seen (firm_name, canonical_name, display_name, first_seen_at)
    """
    from datetime import datetime, timezone
    from uuid import uuid4

    from simstealth.entity.deduplicator import normalize_name, deduplicate
    from simstealth.entity.model import (
        EvidenceItem, FirmMatch,
        Major3PPresence, ReportingAdvantage, SourceClass, SourceVisibility,
        StartupCandidate,
    )

    new_signals: list[RawSignal] = []
    to_persist: list[tuple[str, str, str, datetime]] = []
    now = datetime.now(timezone.utc)

    for sig in unseen_portfolio:
        firm_name = sig.raw_metadata.get("firm_name", "")
        firm_tier = sig.raw_metadata.get("firm_tier", "")
        canonical = normalize_name(sig.startup_name)
        key = (firm_name, canonical)

        to_persist.append((firm_name, canonical, sig.startup_name, now))

        if key in seen:
            continue  # Known portfolio company — not a new announcement

        # First time we've seen this company on this firm's page → new entrant
        new_signals.append(sig)

    # Deduplicate across firms (same company appearing on multiple portfolio pages)
    new_candidates = deduplicate(new_signals) if new_signals else []

    # Tag all evidence on these candidates as same_day_3p (announcement-day)
    for candidate in new_candidates:
        for ev in candidate.evidence:
            ev.source_visibility = SourceVisibility.mainstream_public
            ev.major_3p_presence = Major3PPresence.same_day
            ev.reporting_advantage = ReportingAdvantage.same_day_3p

        # Attach firm match from raw_metadata
        sig = next(
            (s for s in new_signals if normalize_name(s.startup_name) == candidate.canonical_name),
            None,
        )
        if sig:
            firm_name = sig.raw_metadata.get("firm_name", "")
            firm_tier = sig.raw_metadata.get("firm_tier", "")
            if firm_name:
                candidate.firm_matches.append(FirmMatch(
                    firm_name=firm_name,
                    firm_tier=firm_tier,
                    match_confidence=0.95,
                    match_basis="portfolio_page_new_entrant",
                ))

    if new_candidates:
        logger.info(
            "New portfolio entrants: %d companies first seen on tracked firm pages",
            len(new_candidates),
        )

    return new_candidates, to_persist


async def _safe_fetch(
    adapter: SourceAdapter, config: AppConfig, client: httpx.AsyncClient
) -> list[RawSignal]:
    try:
        return await adapter.fetch(config, client)
    except NotImplementedError:
        logger.debug("Adapter %s is not implemented — skipping", adapter.source_id)
        return []
    except Exception as exc:
        logger.error("Adapter %s raised an unexpected error: %s", adapter.source_id, exc)
        return []
