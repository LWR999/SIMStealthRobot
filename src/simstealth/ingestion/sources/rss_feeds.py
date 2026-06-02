"""RSS/Atom feed adapter. IMPLEMENTED — no API key required.

Reads enabled feeds from sources.yaml and scans entries for startup signals.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import feedparser
import httpx

from simstealth.config.models import AppConfig, FeedSource
from simstealth.entity.model import (
    Major3PPresence,
    RawSignal,
    ReportingAdvantage,
    SourceClass,
    SourceVisibility,
)
from simstealth.ingestion.base import SourceAdapter

logger = logging.getLogger(__name__)

# Keywords that suggest a startup announcement in a feed entry
# Funding-announcement keywords: article matched these → already public → same_day_3p
_FUNDING_KEYWORDS = [
    "raises", "raised", "funding", "seed round", "series a", "series b",
    "investment", "investors", "backed", "$", "£", "million",
]

# Early-signal keywords: spinouts, stealth, tech launches before a raise → pre_3p eligible
_EARLY_KEYWORDS = [
    "stealth", "spinout", "spin-out", "spun out", "founded", "launches",
    "launch", "unveils", "emerges", "startup", "start-up", "announces",
]

# Combined for the initial "is this relevant?" gate
_SIGNAL_KEYWORDS = _FUNDING_KEYWORDS + _EARLY_KEYWORDS

_VISIBILITY_MAP: dict[str, SourceVisibility] = {
    "registry": SourceVisibility.obscure_public,
    "publication": SourceVisibility.obscure_public,
    "patent": SourceVisibility.obscure_public,
    "grant": SourceVisibility.obscure_public,
    "newsletter": SourceVisibility.mainstream_public,
    "portfolio": SourceVisibility.mainstream_public,
    "web": SourceVisibility.mainstream_public,
    "other": SourceVisibility.obscure_public,
}


class RSSFeedAdapter(SourceAdapter):
    source_id = "rss_feeds"
    source_name = "RSS Feeds"
    source_class = "newsletter"

    async def fetch(self, config: AppConfig, client: httpx.AsyncClient) -> list[RawSignal]:
        all_feeds = list(config.sources.enabled_feeds()) + [
            _vc_blog_to_feed(b) for b in config.sources.enabled_vc_blogs()
        ]
        max_age_days = config.policy.signal_lookback_days

        signals: list[RawSignal] = []
        for feed_source in all_feeds:
            try:
                feed_signals = await self._fetch_feed(feed_source, client, max_age_days)
                signals.extend(feed_signals)
            except Exception as exc:
                logger.warning("RSS feed %s failed: %s", feed_source.id, exc)

        logger.info("RSS feeds: fetched %d signals from %d feeds", len(signals), len(all_feeds))
        return signals

    async def _fetch_feed(
        self, feed_source: FeedSource, client: httpx.AsyncClient, max_age_days: int = 7
    ) -> list[RawSignal]:
        resp = await client.get(feed_source.url, timeout=15.0, follow_redirects=True)
        if resp.status_code >= 400:
            logger.debug("Feed %s returned %s", feed_source.id, resp.status_code)
            return []

        parsed = feedparser.parse(resp.text)
        signals: list[RawSignal] = []

        for entry in parsed.entries[:30]:  # Cap per-feed processing
            signal = self._entry_to_signal(entry, feed_source, max_age_days)
            if signal:
                signals.append(signal)

        return signals

    def _entry_to_signal(
        self,
        entry: feedparser.FeedParserDict,
        feed_source: FeedSource,
        max_age_days: int = 7,
    ) -> RawSignal | None:
        title = getattr(entry, "title", "") or ""
        summary = getattr(entry, "summary", "") or ""
        link = getattr(entry, "link", "") or ""

        published = getattr(entry, "published_parsed", None)
        if published:
            import time as _time
            observed_at = datetime.fromtimestamp(_time.mktime(published), tz=timezone.utc)
        else:
            observed_at = datetime.now(timezone.utc)

        # Drop entries older than the lookback window
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        if observed_at < cutoff:
            return None

        combined = (title + " " + summary).lower()
        if not any(kw in combined for kw in _SIGNAL_KEYWORDS):
            return None

        # Try to extract a startup name from the title
        startup_name = self._extract_startup_name(title, summary)
        if not startup_name:
            return None

        visibility = _VISIBILITY_MAP.get(feed_source.source_class, SourceVisibility.obscure_public)
        snippet = f'{title}. {summary[:300].strip()}'

        # Determine reporting_advantage by source class + keyword context:
        #   portfolio / vc_blog       → same_day_3p (public announcement)
        #   newsletter + funding kw   → same_day_3p (e.g. "Geordie Raises $30M")
        #   newsletter + early kw     → pre_3p (spinout, stealth, tech launch)
        #   publication / grant / web → pre_3p (academic, grants, stealth profiles)
        is_portfolio_source = feed_source.source_class == "portfolio"
        is_newsletter = feed_source.source_class == "newsletter"
        has_funding_signal = any(kw in combined for kw in _FUNDING_KEYWORDS)

        if is_portfolio_source or (is_newsletter and has_funding_signal):
            reporting_advantage = ReportingAdvantage.same_day_3p
            major_3p = Major3PPresence.same_day
        else:
            reporting_advantage = ReportingAdvantage.pre_3p
            major_3p = Major3PPresence.none

        raw_metadata: dict = {
            "feed_id": feed_source.id,
            "feed_signal_types": feed_source.signal_types,
            "raw_title": title,
        }
        if feed_source.firm_name:
            raw_metadata["firm_name"] = feed_source.firm_name

        return RawSignal(
            startup_name=startup_name,
            snippet=snippet,
            source_url=link,
            source_class=SourceClass(feed_source.source_class)
            if feed_source.source_class in SourceClass.__members__
            else SourceClass.newsletter,
            source_name=feed_source.label,
            observed_at=observed_at,
            source_visibility=visibility,
            major_3p_presence=major_3p,
            reporting_advantage=reporting_advantage,
            raw_metadata=raw_metadata,
        )

    def _extract_startup_name(self, title: str, summary: str) -> str | None:
        """Heuristic: return first capitalized token sequence before a verb keyword."""
        import re
        # Pattern: "CompanyName raises $Xm" or "CompanyName launches..."
        # re.IGNORECASE so "Raises" matches as well as "raises"
        patterns = [
            r"^([A-Z][A-Za-z0-9\s\-\.]{2,40}?)\s+(?:raises?|launches?|announces?|unveils?|closes?|secures?|backs?)",
            r"^([A-Z][A-Za-z0-9\s\-\.]{2,40}?),?\s+(?:a|an|the)\s+\w+\s+startup",
        ]
        for pattern in patterns:
            m = re.match(pattern, title.strip(), re.IGNORECASE)
            if m:
                candidate = m.group(1).strip()
                if 3 <= len(candidate) <= 50:
                    return candidate
        return None


def _vc_blog_to_feed(blog) -> FeedSource:
    return FeedSource(
        id=blog.id,
        url=blog.url,
        label=blog.label,
        source_class=blog.source_class,
        signal_types=[],
        enabled=blog.enabled,
        firm_name=blog.firm_name,
    )
