"""Main entry point. Starts APScheduler daemon with the configured cron job."""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from dotenv import load_dotenv
from rich.logging import RichHandler

from simstealth.config.loader import load_config
from simstealth.config.models import AppConfig

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[RichHandler(rich_tracebacks=True)],
)
logger = logging.getLogger("simstealth")


async def run_pipeline(config: AppConfig) -> None:
    """Full pipeline: ingest → score → alert → report → persist."""
    from simstealth.alerting.immediate_alerts import identify_alerts
    from simstealth.entity.model import RunMetadata
    from simstealth.ingestion.pipeline import run_ingestion, surface_new_portfolio_entrants
    from simstealth.persistence.database import (
        get_session,
        has_prior_runs,
        load_seen_portfolio,
        mark_portfolio_seen,
        save_alert_event,
        save_candidates,
        save_report_entries,
        save_report_run,
        update_report_path,
    )
    from simstealth.papers.ingestor import fetch_papers
    from simstealth.reporting.builder import build_report
    from simstealth.reporting.mailer import send_email
    from simstealth.reporting.renderer import render_alert, render_report
    from simstealth.scoring.engine import ScoringEngine

    run_id = str(uuid4())
    run_at = datetime.now(timezone.utc)
    logger.info("=== Pipeline run started (id=%s) ===", run_id)

    # ── Ingestion ──────────────────────────────────────────────────────────────
    candidates, total_signals, unseen_portfolio = await run_ingestion(config)

    # ── New portfolio entrants (e.g. MokN-style same-day announcements) ────────
    with get_session() as session:
        is_first_run = not has_prior_runs(session)
        seen = load_seen_portfolio(session)

    if is_first_run:
        # Seed the portfolio_seen table but don't surface anything as "new"
        with get_session() as session:
            from simstealth.entity.deduplicator import normalize_name
            entries = [
                (s.raw_metadata.get("firm_name", ""), normalize_name(s.startup_name), s.startup_name, run_at)
                for s in unseen_portfolio
            ]
            mark_portfolio_seen(session, entries)
        logger.info("First run: seeded portfolio_seen with %d companies (none surfaced as new)", len(entries))
    else:
        new_entrants, to_persist = surface_new_portfolio_entrants(unseen_portfolio, seen)
        if new_entrants:
            candidates.extend(new_entrants)
            logger.info("Added %d new portfolio entrants to candidates", len(new_entrants))
        with get_session() as session:
            mark_portfolio_seen(session, to_persist)

    if not candidates:
        logger.warning("No candidates found this run.")

    # ── Persist candidates ─────────────────────────────────────────────────────
    with get_session() as session:
        save_candidates(session, candidates)

    # ── Scoring ────────────────────────────────────────────────────────────────
    engine = ScoringEngine(config)
    scored = engine.score(candidates)

    overlap_count = sum(1 for s in scored if s.section.value == "overlap")

    # ── Immediate alerts ───────────────────────────────────────────────────────
    alert_events = identify_alerts(scored, config)

    if alert_events and config.policy.alerts.send_immediately:
        from simstealth.reporting.renderer import render_alert
        for alert in alert_events:
            html = render_alert(alert)
            subject = (
                f"[URGENT] Stealth Alert — {alert.startup.candidate.name}"
                f" — {run_at.strftime('%d %b %Y')}"
            )
            sent = send_email(subject, html, config.policy.recipients)
            with get_session() as session:
                save_alert_event(
                    session,
                    str(alert.startup.candidate.id),
                    alert.reason,
                    alert.startup.action_priority_score,
                    email_sent=sent,
                )

    # ── Persist report run (before HTML, to get the run_id) ───────────────────
    meta = RunMetadata(
        id=uuid4(),
        run_at=run_at,
        ranking_mode=config.policy.report.ranking_mode,
        total_candidates=len(candidates),
        total_surfaced=len(scored),
        overlap_count=overlap_count,
        alert_count=len(alert_events),
    )

    with get_session() as session:
        save_report_run(session, meta)
        save_report_entries(session, str(meta.id), scored)

    # ── Research Papers To Watch ───────────────────────────────────────────────
    async with httpx.AsyncClient(timeout=30.0) as papers_client:
        papers = await fetch_papers(
            papers_client,
            lookback_days=config.policy.papers_lookback_days,
            top_n=10,
        )
    logger.info("Papers to watch: %d selected", len(papers))

    # ── Build and render report ────────────────────────────────────────────────
    watched_firms = [f.name for _, f in config.firms.all_firms()]
    context = build_report(
        scored, meta, alert_events, papers, candidates,
        watched_firms=watched_firms,
        show_intake_draft=config.policy.intake.show_intake_draft,
    )
    html = render_report(context)

    # ── Persist HTML file ──────────────────────────────────────────────────────
    reports_dir = Path(os.getenv("REPORTS_DIR", "data/reports"))
    report_path = reports_dir / run_at.strftime("%Y/%m") / f"stealth_report_{run_at.strftime('%Y%m%d_%H%M%S')}.html"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(html, encoding="utf-8")
    logger.info("Report saved to %s", report_path)

    with get_session() as session:
        update_report_path(session, str(meta.id), str(report_path))

    # ── Send digest email ──────────────────────────────────────────────────────
    subject = f"Stealth Detection Report — {run_at.strftime('%d %b %Y')}"
    sent = send_email(subject, html, config.policy.recipients)

    logger.info(
        "=== Run complete: %d candidates, %d surfaced, %d overlap, %d alerts. Email: %s ===",
        len(candidates), len(scored), overlap_count, len(alert_events),
        "sent" if sent else "skipped (no SMTP credentials)",
    )


async def _run_scheduler(config: AppConfig) -> None:
    """Start the AsyncIOScheduler inside a running event loop."""
    tz = ZoneInfo(config.policy.schedule.timezone)
    scheduler = AsyncIOScheduler()
    trigger = CronTrigger.from_crontab(config.policy.schedule.cron, timezone=tz)

    scheduler.add_job(
        run_pipeline,
        trigger=trigger,
        args=[config],
        id="daily_pipeline",
        name="SIMStealthRobot daily pipeline",
    )

    scheduler.start()
    logger.info(
        "Scheduler started. Next run: %s (cron: %s, tz: %s)",
        scheduler.get_job("daily_pipeline").next_run_time,
        config.policy.schedule.cron,
        config.policy.schedule.timezone,
    )

    try:
        await asyncio.Event().wait()  # block until KeyboardInterrupt
    except (KeyboardInterrupt, SystemExit):
        pass
    finally:
        logger.info("Shutting down scheduler")
        scheduler.shutdown()


def main() -> None:
    import sys
    run_now = "--now" in sys.argv

    load_dotenv()

    config_dir = Path(os.getenv("CONFIG_DIR", "config"))
    config = load_config(config_dir)

    from simstealth.persistence.database import init_db
    init_db()

    if run_now or not config.policy.schedule.enabled:
        logger.info("Running pipeline immediately")
        asyncio.run(run_pipeline(config))
        return

    asyncio.run(_run_scheduler(config))


if __name__ == "__main__":
    main()
