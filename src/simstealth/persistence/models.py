"""SQLAlchemy ORM models. Separate from the in-memory entity model."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class StartupORM(Base):
    __tablename__ = "startups"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    canonical_name: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    aliases: Mapped[dict] = mapped_column(JSON, default=list)
    location: Mapped[str | None] = mapped_column(Text)
    founded_year: Mapped[int | None] = mapped_column(Integer)
    vertical: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    evidence: Mapped[list[EvidenceORM]] = relationship("EvidenceORM", back_populates="startup")
    firm_matches: Mapped[list[FirmMatchORM]] = relationship("FirmMatchORM", back_populates="startup")
    report_entries: Mapped[list[ReportEntryORM]] = relationship("ReportEntryORM", back_populates="startup")


class EvidenceORM(Base):
    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    startup_id: Mapped[str] = mapped_column(String(36), ForeignKey("startups.id"), nullable=False, index=True)
    snippet: Mapped[str] = mapped_column(Text, nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_class: Mapped[str] = mapped_column(String(50), nullable=False)
    source_name: Mapped[str] = mapped_column(Text, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    source_visibility: Mapped[str] = mapped_column(String(30), nullable=False, default="obscure_public")
    major_3p_presence: Mapped[str] = mapped_column(String(30), nullable=False, default="none")
    reporting_advantage: Mapped[str] = mapped_column(String(30), nullable=False, default="pre_3p")
    raw_metadata: Mapped[dict] = mapped_column(JSON, default=dict)

    startup: Mapped[StartupORM] = relationship("StartupORM", back_populates="evidence")


class ReportRunORM(Base):
    __tablename__ = "report_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)
    ranking_mode: Mapped[str] = mapped_column(String(20), nullable=False)
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_surfaced: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    overlap_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    alert_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    html_report_path: Mapped[str | None] = mapped_column(Text)

    entries: Mapped[list[ReportEntryORM]] = relationship("ReportEntryORM", back_populates="run")


class ReportEntryORM(Base):
    __tablename__ = "report_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    report_run_id: Mapped[str] = mapped_column(String(36), ForeignKey("report_runs.id"), nullable=False, index=True)
    startup_id: Mapped[str] = mapped_column(String(36), ForeignKey("startups.id"), nullable=False, index=True)
    section: Mapped[str] = mapped_column(String(20), nullable=False)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    uk_vc_score: Mapped[float] = mapped_column(Float, nullable=False)
    research_led_score: Mapped[float] = mapped_column(Float, nullable=False)
    action_priority_score: Mapped[float] = mapped_column(Float, nullable=False)
    intake_completeness_score: Mapped[float] = mapped_column(Float, nullable=False)
    intake_readiness: Mapped[str] = mapped_column(String(20), nullable=False)
    reporting_advantage: Mapped[str] = mapped_column(String(20), nullable=False)
    intake_draft: Mapped[dict] = mapped_column(JSON, default=dict)

    run: Mapped[ReportRunORM] = relationship("ReportRunORM", back_populates="entries")
    startup: Mapped[StartupORM] = relationship("StartupORM", back_populates="report_entries")


class FirmMatchORM(Base):
    __tablename__ = "firm_matches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    startup_id: Mapped[str] = mapped_column(String(36), ForeignKey("startups.id"), nullable=False, index=True)
    firm_name: Mapped[str] = mapped_column(Text, nullable=False)
    firm_tier: Mapped[str] = mapped_column(String(30), nullable=False)
    match_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    match_basis: Mapped[str] = mapped_column(Text, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    startup: Mapped[StartupORM] = relationship("StartupORM", back_populates="firm_matches")


class AlertEventORM(Base):
    __tablename__ = "alert_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    startup_id: Mapped[str] = mapped_column(String(36), ForeignKey("startups.id"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    action_priority_score: Mapped[float | None] = mapped_column(Float)
    fired_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    email_sent: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class PortfolioSeenORM(Base):
    """Tracks every company ever seen on a VC portfolio page.

    New entrants (not seen on a prior run) are surfaced as same_day_3p candidates,
    catching announcements like a Series A with a tracked firm on announcement day.
    """
    __tablename__ = "portfolio_seen"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    firm_name: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    canonical_name: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(Text, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
