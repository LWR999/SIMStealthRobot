#!/usr/bin/env python
"""Run a full end-to-end demo with mock data. No API keys required.

Produces a real HTML report in data/reports/ and prints a summary.
Safe to run at any time — uses only fixture data.

Usage:
  python scripts/demo_mode.py
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from dotenv import load_dotenv


async def run_demo() -> None:
    from rich.console import Console
    from rich.panel import Panel

    console = Console()
    console.print(Panel("[bold cyan]SIMStealthRobot Demo Mode[/bold cyan]\nRunning with mock fixture data — no live API calls.", expand=False))

    from simstealth.config.loader import load_config
    from simstealth.persistence.database import init_db

    config = load_config(Path("config"))
    config.policy.demo_mode = True

    init_db()

    from simstealth.alerting.immediate_alerts import identify_alerts
    from simstealth.entity.model import RunMetadata
    from simstealth.ingestion.pipeline import run_ingestion
    from simstealth.persistence.database import (
        get_session,
        save_candidates,
        save_report_entries,
        save_report_run,
        update_report_path,
    )
    from simstealth.reporting.builder import build_report
    from simstealth.reporting.renderer import render_report
    from simstealth.scoring.engine import ScoringEngine
    from datetime import datetime, timezone
    from pathlib import Path as P
    import os
    from uuid import uuid4

    console.print("[dim]→ Ingesting from mock source...[/dim]")
    candidates, total_signals = await run_ingestion(config)
    console.print(f"  {len(candidates)} candidates from {total_signals} raw signals")

    with get_session() as session:
        save_candidates(session, candidates)

    console.print("[dim]→ Scoring candidates...[/dim]")
    engine = ScoringEngine(config)
    scored = engine.score(candidates)

    overlap_count = sum(1 for s in scored if s.section.value == "overlap")
    console.print(f"  {len(scored)} surfaced ({overlap_count} overlap)")

    alert_events = identify_alerts(scored, config)
    if alert_events:
        console.print(f"[bold red]  {len(alert_events)} immediate alert(s) triggered[/bold red]")

    run_at = datetime.now(timezone.utc)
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

    context = build_report(scored, meta, alert_events)
    html = render_report(context)

    reports_dir = P(os.getenv("REPORTS_DIR", "data/reports"))
    report_path = reports_dir / run_at.strftime("%Y/%m") / f"stealth_report_{run_at.strftime('%Y%m%d_%H%M%S')}_DEMO.html"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(html, encoding="utf-8")

    with get_session() as session:
        update_report_path(session, str(meta.id), str(report_path))

    console.print(f"\n[bold green]✓ Demo report saved:[/bold green] {report_path}")
    console.print("\n[bold]Summary:[/bold]")
    for section in context.sections:
        console.print(f"  {section.label}: {len(section.cards)} startup(s)")
        for card in section.cards:
            console.print(
                f"    • [bold]{card.name}[/bold] — "
                f"UK VC: {card.uk_vc_score:.0%}, Research: {card.research_led_score:.0%}, "
                f"Priority: {card.action_priority_score:.0%}"
            )

    console.print(f"\n[dim]Open the report: open {report_path}[/dim]")


if __name__ == "__main__":
    load_dotenv()
    asyncio.run(run_demo())
