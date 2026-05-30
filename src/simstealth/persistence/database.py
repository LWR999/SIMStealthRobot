"""SQLAlchemy engine, session factory, and persistence helpers."""
from __future__ import annotations

import logging
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Generator
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from simstealth.entity.model import (
    FirmMatch,
    RunMetadata,
    ScoredStartup,
    StartupCandidate,
)
from simstealth.persistence.models import (
    AlertEventORM,
    Base,
    EvidenceORM,
    FirmMatchORM,
    PortfolioSeenORM,
    ReportEntryORM,
    ReportRunORM,
    StartupORM,
)

logger = logging.getLogger(__name__)

_engine = None
_SessionFactory = None


def init_db(database_url: str | None = None) -> None:
    """Create tables and initialise the session factory. Call once at startup."""
    global _engine, _SessionFactory

    url = database_url or os.getenv("DATABASE_URL", "sqlite:///data/db/stealth.db")

    # Ensure the directory exists for SQLite
    if url.startswith("sqlite:///"):
        db_path = Path(url[len("sqlite:///"):])
        db_path.parent.mkdir(parents=True, exist_ok=True)

    _engine = create_engine(url, echo=False)
    Base.metadata.create_all(_engine)
    _SessionFactory = sessionmaker(bind=_engine)
    logger.info("Database initialised at %s", url)


@contextmanager
def get_session() -> Generator[Session, None, None]:
    if _SessionFactory is None:
        raise RuntimeError("Database not initialised. Call init_db() first.")
    session = _SessionFactory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# ── Persistence helpers ───────────────────────────────────────────────────────

def save_candidates(session: Session, candidates: list[StartupCandidate]) -> None:
    """Upsert startups and their evidence into the database."""
    now = datetime.now(timezone.utc)

    for candidate in candidates:
        existing = session.get(StartupORM, str(candidate.id))
        if existing:
            existing.name = candidate.name
            existing.aliases = list(set(existing.aliases or []) | set(candidate.aliases))
            existing.location = candidate.location or existing.location
            existing.description = candidate.description or existing.description
            existing.website = candidate.website or existing.website
            existing.updated_at = now
        else:
            session.add(StartupORM(
                id=str(candidate.id),
                name=candidate.name,
                canonical_name=candidate.canonical_name,
                aliases=candidate.aliases,
                location=candidate.location,
                vertical=candidate.vertical,
                description=candidate.description,
                website=candidate.website,
                created_at=now,
                updated_at=now,
            ))

        for ev in candidate.evidence:
            if not session.get(EvidenceORM, str(ev.id)):
                session.add(EvidenceORM(
                    id=str(ev.id),
                    startup_id=str(candidate.id),
                    snippet=ev.snippet,
                    source_url=ev.source_url,
                    source_class=ev.source_class.value,
                    source_name=ev.source_name,
                    observed_at=ev.observed_at,
                    source_visibility=ev.source_visibility.value,
                    major_3p_presence=ev.major_3p_presence.value,
                    reporting_advantage=ev.reporting_advantage.value,
                    raw_metadata=ev.raw_metadata,
                ))

        for fm in candidate.firm_matches:
            session.add(FirmMatchORM(
                id=str(uuid4()),
                startup_id=str(candidate.id),
                firm_name=fm.firm_name,
                firm_tier=fm.firm_tier,
                match_confidence=fm.match_confidence,
                match_basis=fm.match_basis,
                observed_at=now,
            ))


def save_report_run(session: Session, meta: RunMetadata) -> ReportRunORM:
    run = ReportRunORM(
        id=str(meta.id),
        run_at=meta.run_at,
        ranking_mode=meta.ranking_mode,
        total_candidates=meta.total_candidates,
        total_surfaced=meta.total_surfaced,
        overlap_count=meta.overlap_count,
        alert_count=meta.alert_count,
    )
    session.add(run)
    return run


def save_report_entries(session: Session, run_id: str, scored: list[ScoredStartup]) -> None:
    for rank, ss in enumerate(scored, start=1):
        draft_serialised = {
            k: {"value": v.value, "status": v.status.value}
            for k, v in ss.intake_draft.items()
        }
        session.add(ReportEntryORM(
            id=str(uuid4()),
            report_run_id=run_id,
            startup_id=str(ss.candidate.id),
            section=ss.section.value,
            rank=rank,
            uk_vc_score=ss.uk_vc_score,
            research_led_score=ss.research_led_score,
            action_priority_score=ss.action_priority_score,
            intake_completeness_score=ss.intake_completeness_score,
            intake_readiness=ss.intake_readiness.value,
            reporting_advantage=ss.reporting_advantage.value,
            intake_draft=draft_serialised,
        ))


def update_report_path(session: Session, run_id: str, html_path: str) -> None:
    run = session.get(ReportRunORM, run_id)
    if run:
        run.html_report_path = html_path


def has_prior_runs(session: Session) -> bool:
    """True if at least one pipeline run has completed before."""
    from sqlalchemy import func
    return (session.execute(select(func.count(ReportRunORM.id))).scalar() or 0) > 0


def load_seen_portfolio(session: Session) -> set[tuple[str, str]]:
    """Return set of (firm_name, canonical_name) already seen on portfolio pages."""
    rows = session.execute(
        select(PortfolioSeenORM.firm_name, PortfolioSeenORM.canonical_name)
    ).all()
    return {(r.firm_name, r.canonical_name) for r in rows}


def mark_portfolio_seen(
    session: Session,
    entries: list[tuple[str, str, str, datetime]],
) -> None:
    """Upsert portfolio company entries. entries = [(firm_name, canonical_name, display_name, first_seen_at)]."""
    for firm_name, canonical_name, display_name, first_seen_at in entries:
        exists = session.execute(
            select(PortfolioSeenORM).filter_by(
                firm_name=firm_name, canonical_name=canonical_name
            )
        ).first()
        if not exists:
            session.add(PortfolioSeenORM(
                id=str(uuid4()),
                firm_name=firm_name,
                canonical_name=canonical_name,
                display_name=display_name,
                first_seen_at=first_seen_at,
            ))


def save_alert_event(
    session: Session,
    startup_id: str,
    reason: str,
    action_priority_score: float | None,
    email_sent: bool,
) -> None:
    session.add(AlertEventORM(
        id=str(uuid4()),
        startup_id=startup_id,
        reason=reason,
        action_priority_score=action_priority_score,
        fired_at=datetime.now(timezone.utc),
        email_sent=email_sent,
    ))
