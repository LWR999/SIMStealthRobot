"""Immediate alert logic. Fires before the daily digest for high-priority candidates."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from simstealth.config.models import AppConfig
from simstealth.entity.model import ScoredStartup

logger = logging.getLogger(__name__)


@dataclass
class AlertEvent:
    startup: ScoredStartup
    reason: str
    is_large_seed: bool
    is_tier1: bool
    is_same_day_3p: bool


def identify_alerts(scored: list[ScoredStartup], config: AppConfig) -> list[AlertEvent]:
    """Identify candidates that qualify for immediate alerts.

    Criteria (OR logic — either condition triggers):
      1. Funding amount >= large_seed_threshold_usd
      2. Tier-1 firm association (alert_on_association: true in firms.yaml)
    """
    if not config.policy.alerts.send_immediately:
        return []

    alerts: list[AlertEvent] = []
    threshold = config.policy.alerts.large_seed_threshold_usd

    for ss in scored:
        fv = ss.feature_vector
        candidate = ss.candidate

        is_large_seed = fv.funding_amount_usd is not None and fv.funding_amount_usd >= threshold
        is_tier1 = candidate.has_tier1_match() and config.policy.alerts.tier1_firm_alert

        if not (is_large_seed or is_tier1):
            continue

        from simstealth.entity.model import ReportingAdvantage
        is_same_day_3p = ss.reporting_advantage == ReportingAdvantage.same_day_3p

        reasons: list[str] = []
        if is_large_seed:
            amt = fv.funding_amount_usd / 1_000_000
            reasons.append(f"large AI/ML seed raise (${amt:.1f}M ≥ ${threshold/1_000_000:.1f}M threshold)")
        if is_tier1:
            tier1_firms = [m.firm_name for m in candidate.firm_matches if m.firm_tier.startswith("T1")]
            reasons.append(f"Tier-1 firm association: {', '.join(tier1_firms)}")

        alerts.append(AlertEvent(
            startup=ss,
            reason="; ".join(reasons),
            is_large_seed=is_large_seed,
            is_tier1=is_tier1,
            is_same_day_3p=is_same_day_3p,
        ))
        logger.info("Alert triggered for %s: %s", candidate.name, "; ".join(reasons))

    return alerts
