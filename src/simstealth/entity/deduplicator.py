"""Cross-source entity resolution. v1: exact + normalized name matching."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from uuid import uuid4

from simstealth.entity.model import (
    EvidenceItem,
    Major3PPresence,
    RawSignal,
    ReportingAdvantage,
    SourceClass,
    SourceVisibility,
    StartupCandidate,
)

_CORP_SUFFIXES = re.compile(
    r"\b(ltd|limited|inc|incorporated|corp|corporation|llc|plc|gmbh|sas|bv|nv|oy|ab|"
    r"technologies|technology|tech|labs|lab|ai|systems|solutions|software|group|holdings)\b",
    re.IGNORECASE,
)

_NON_ALPHA = re.compile(r"[^\w\s]")
_WHITESPACE = re.compile(r"\s+")


def normalize_name(name: str) -> str:
    """Normalize a company name for deduplication comparison."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    name = name.lower()
    name = _CORP_SUFFIXES.sub("", name)
    name = _NON_ALPHA.sub(" ", name)
    name = _WHITESPACE.sub(" ", name).strip()
    return name


def deduplicate(signals: list[RawSignal]) -> list[StartupCandidate]:
    """Group signals by normalized name and build one StartupCandidate per unique entity."""
    groups: dict[str, list[RawSignal]] = {}
    for signal in signals:
        key = normalize_name(signal.startup_name)
        if not key:
            continue
        groups.setdefault(key, []).append(signal)

    candidates: list[StartupCandidate] = []
    for canonical_name, group in groups.items():
        startup_id = uuid4()
        seen_names = {s.startup_name for s in group}
        canonical_display_name = _pick_canonical(group)

        evidence = [
            EvidenceItem(
                id=uuid4(),
                startup_id=startup_id,
                snippet=s.snippet,
                source_url=s.source_url,
                source_class=SourceClass(s.source_class)
                if isinstance(s.source_class, str)
                else s.source_class,
                source_name=s.source_name,
                observed_at=s.observed_at,
                source_visibility=s.source_visibility,
                major_3p_presence=s.major_3p_presence,
                reporting_advantage=s.reporting_advantage,
                raw_metadata=s.raw_metadata,
            )
            for s in group
        ]

        location = next(
            (s.raw_metadata.get("location") for s in group if s.raw_metadata.get("location")),
            None,
        )
        website = next(
            (s.raw_metadata.get("website") for s in group if s.raw_metadata.get("website")),
            None,
        )
        description = next(
            (s.raw_metadata.get("description") for s in group if s.raw_metadata.get("description")),
            None,
        )

        candidates.append(
            StartupCandidate(
                id=startup_id,
                name=canonical_display_name,
                canonical_name=canonical_name,
                aliases=list(seen_names - {canonical_display_name}),
                evidence=evidence,
                location=location,
                website=website,
                description=description,
            )
        )

    return candidates


def _pick_canonical(group: list[RawSignal]) -> str:
    """Prefer the longest name (usually the most complete form)."""
    return max((s.startup_name for s in group), key=len)
