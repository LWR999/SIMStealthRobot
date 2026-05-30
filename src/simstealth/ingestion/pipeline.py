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


async def run_ingestion(config: AppConfig) -> tuple[list[StartupCandidate], int]:
    """Run all enabled source adapters in parallel.

    Returns (candidates, total_raw_signals).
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
    portfolio_signals_added = _enrich_with_portfolio(candidates, portfolio_signals)
    logger.info(
        "Deduplication: %d discovery signals → %d candidates (%d enriched by portfolio signals)",
        len(discovery_signals), len(candidates), portfolio_signals_added,
    )

    return candidates, len(discovery_signals) + len(portfolio_signals)


def _enrich_with_portfolio(
    candidates: list[StartupCandidate], portfolio_signals: list[RawSignal]
) -> int:
    """Add portfolio evidence to candidates already found via discovery sources.

    Portfolio signals are only attached if the company name already exists in
    the candidate set (i.e. we found them independently first). This prevents
    VC portfolio pages from being the sole reason a company appears in the report.
    """
    from simstealth.entity.deduplicator import normalize_name
    from simstealth.entity.model import EvidenceItem, Major3PPresence, ReportingAdvantage, SourceClass, SourceVisibility
    from datetime import datetime, timezone
    from uuid import uuid4

    canonical_map = {c.canonical_name: c for c in candidates}
    enriched = 0

    for sig in portfolio_signals:
        key = normalize_name(sig.startup_name)
        candidate = canonical_map.get(key)
        if candidate is None:
            continue  # Not in discovery set — skip entirely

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

    return enriched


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
