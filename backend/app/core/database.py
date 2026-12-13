"""Application database models and session factory (SQLAlchemy 2.0).

Supports PostgreSQL in production/Docker (`postgresql+psycopg://...`) and
zero-setup SQLite locally (`sqlite:///./talent_scout.db`).
Kept strictly separate from LangGraph's execution checkpointer.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generator

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


class AnalysisRecord(Base):
    """Top-level record for a Talent Market Scout analysis run."""

    __tablename__ = "analyses"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    thread_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(32), index=True, default="running")
    current_stage: Mapped[str] = mapped_column(String(64), default="intake")
    role: Mapped[str] = mapped_column(String(255))
    location: Mapped[str] = mapped_column(String(255))
    data_source: Mapped[str] = mapped_column(String(32), default="live")

    request_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    pending_interrupt: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    search_plan_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    brief_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    markdown_report: Mapped[str | None] = mapped_column(Text, nullable=True)
    run_notes_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    total_postings: Mapped[int] = mapped_column(Integer, default=0)
    search_attempts: Mapped[int] = mapped_column(Integer, default=0)
    errors_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    warnings_json: Mapped[list[str]] = mapped_column(JSON, default=list)
    worker_statuses_json: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    postings: Mapped[list[JobPostingRecord]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )


class JobPostingRecord(Base):
    """Cleaned, deduplicated job postings linked to an analysis run."""

    __tablename__ = "job_postings"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analyses.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(String(128), index=True)
    source: Mapped[str] = mapped_column(String(32), default="adzuna")
    title: Mapped[str] = mapped_column(String(500))
    company: Mapped[str] = mapped_column(String(300))
    location: Mapped[str] = mapped_column(String(300))
    description: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(Text, default="")
    posted_at: Mapped[str | None] = mapped_column(String(64), nullable=True)

    salary_min_annual: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_max_annual: Mapped[float | None] = mapped_column(Float, nullable=True)
    salary_currency: Mapped[str] = mapped_column(String(12), default="USD")
    salary_disclosed: Mapped[bool] = mapped_column(Boolean, default=False)
    is_remote: Mapped[bool] = mapped_column(Boolean, default=False)
    skills_json: Mapped[list[str]] = mapped_column(JSON, default=list)

    analysis: Mapped[AnalysisRecord] = relationship(back_populates="postings")


_engine = None
_SessionLocal = None


def get_engine():
    """Create or return the cached SQLAlchemy engine."""
    global _engine, _SessionLocal
    if _engine is None:
        settings = get_settings()
        connect_args = (
            {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
        )
        _engine = create_engine(
            settings.database_url,
            connect_args=connect_args,
            pool_pre_ping=True,
        )
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, autocommit=False)
    return _engine


def init_db() -> None:
    """Create database tables if they do not exist."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)


def get_session() -> Session:
    """Return a new database session."""
    if _SessionLocal is None:
        get_engine()
    assert _SessionLocal is not None
    return _SessionLocal()


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a DB session."""
    db = get_session()
    try:
        yield db
    finally:
        db.close()
