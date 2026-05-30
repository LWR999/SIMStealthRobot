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

    all_signals: list[RawSignal] = []
    for adapter, signals in zip(adapters, results):
        logger.info("  %s → %d signals", adapter.source_id, len(signals))
        all_signals.extend(signals)

    logger.info("Ingestion complete: %d raw signals from %d adapters", len(all_signals), len(adapters))

    candidates = deduplicate(all_signals)
    logger.info("Deduplication: %d raw signals → %d candidates", len(all_signals), len(candidates))

    return candidates, len(all_signals)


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
