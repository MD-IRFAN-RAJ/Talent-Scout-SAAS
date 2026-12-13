"""FastAPI REST + Server-Sent Events endpoints for Talent Market Scout."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.core.config import get_settings
from app.core.database import AnalysisRecord, JobPostingRecord, get_db
from app.core.events import event_bus
from app.schemas.models import (
    AnalysisReportResponse,
    AnalysisStatusResponse,
    CreateAnalysisResponse,
    HiringRequest,
    MarketBrief,
    ResumeAnalysisRequest,
    SearchPlan,
)
from app.services.analysis_service import resume_analysis, start_analysis

router = APIRouter()


def _get_record_or_404(db: Session, analysis_id: str) -> AnalysisRecord:
    record = db.get(AnalysisRecord, analysis_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Analysis '{analysis_id}' not found.")
    return record


def _to_status_response(record: AnalysisRecord) -> AnalysisStatusResponse:
    plan = SearchPlan.model_validate(record.search_plan_json) if record.search_plan_json else None
    return AnalysisStatusResponse(
        id=record.id,
        thread_id=record.thread_id,
        status=record.status,
        current_stage=record.current_stage,
        role=record.role,
        location=record.location,
        data_source=record.data_source,
        total_postings=record.total_postings,
        search_attempts=record.search_attempts,
        pending_interrupt=record.pending_interrupt,
        search_plan=plan,
        worker_statuses=record.worker_statuses_json or {},
        warnings=record.warnings_json or [],
        errors=record.errors_json or [],
        created_at=record.created_at.isoformat(),
        updated_at=record.updated_at.isoformat(),
    )


@router.get("/health")
def health_check():
    """Health & non-secret runtime capability probe."""
    settings = get_settings()
    return {
        "status": "ok",
        "app": settings.app_name,
        "llm_provider": settings.llm_provider if settings.has_llm_credentials else "deterministic-fallback",
        "adzuna_configured": settings.has_adzuna_credentials,
        "mock_jobs_enabled": settings.use_mock_jobs,
        "checkpointer": settings.checkpointer_backend,
        "providers_summary": settings.provider_credential_status(),
    }


@router.get("/api/providers")
def get_providers_status():
    """Return safe, non-secret health monitoring metrics for all 8 job-data providers."""
    from app.integrations.jobs.registry import get_provider_registry

    registry = get_provider_registry()
    return {
        "providers": registry.get_health_report(),
    }


@router.post("/api/analyses", response_model=CreateAnalysisResponse, status_code=201)
def create_analysis(request: HiringRequest, db: Session = Depends(get_db)):
    """Start a new Talent Market Scout workflow run."""
    record = start_analysis(db, request)
    return CreateAnalysisResponse(
        id=record.id,
        thread_id=record.thread_id,
        status=record.status,
        current_stage=record.current_stage,
        pending_interrupt=record.pending_interrupt,
    )


@router.post("/api/analyses/{analysis_id}/resume", response_model=AnalysisStatusResponse)
def resume_analysis_endpoint(
    analysis_id: str,
    payload: ResumeAnalysisRequest,
    db: Session = Depends(get_db),
):
    """Resume a paused graph execution (clarification answers or search plan approval)."""
    record = _get_record_or_404(db, analysis_id)
    if record.status != "awaiting_input":
        raise HTTPException(
            status_code=409,
            detail=f"Analysis '{analysis_id}' is not paused awaiting input (status={record.status}).",
        )
    updated = resume_analysis(db, record, payload)
    return _to_status_response(updated)


@router.get("/api/analyses/{analysis_id}", response_model=AnalysisStatusResponse)
def get_analysis(analysis_id: str, db: Session = Depends(get_db)):
    """Fetch current execution status, stage, warnings, and any pending HITL interrupt."""
    record = _get_record_or_404(db, analysis_id)
    return _to_status_response(record)


@router.get("/api/analyses/{analysis_id}/report", response_model=AnalysisReportResponse)
def get_analysis_report(analysis_id: str, db: Session = Depends(get_db)):
    """Return the completed structured JSON MarketBrief and Markdown report."""
    record = _get_record_or_404(db, analysis_id)
    if not record.brief_json:
        raise HTTPException(
            status_code=409,
            detail=f"Report not yet available (current status={record.status}, stage={record.current_stage}).",
        )
    return AnalysisReportResponse(
        id=record.id,
        status=record.status,
        brief=MarketBrief.model_validate(record.brief_json),
        markdown_report=record.markdown_report or "",
    )


@router.get("/api/analyses/{analysis_id}/postings")
def get_analysis_postings(
    analysis_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """Return cleaned, deduplicated job postings supporting an analysis run."""
    _get_record_or_404(db, analysis_id)
    rows = (
        db.query(JobPostingRecord)
        .filter(JobPostingRecord.analysis_id == analysis_id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    total = (
        db.query(JobPostingRecord)
        .filter(JobPostingRecord.analysis_id == analysis_id)
        .count()
    )
    return {
        "analysis_id": analysis_id,
        "total": total,
        "offset": offset,
        "limit": limit,
        "items": [
            {
                "id": r.id,
                "source_id": r.source_id,
                "source": r.source,
                "title": r.title,
                "company": r.company,
                "location": r.location,
                "url": r.url,
                "posted_at": r.posted_at,
                "salary_min_annual": r.salary_min_annual,
                "salary_max_annual": r.salary_max_annual,
                "salary_currency": r.salary_currency,
                "salary_disclosed": r.salary_disclosed,
                "is_remote": r.is_remote,
                "skills": r.skills_json or [],
            }
            for r in rows
        ],
    }


@router.get("/api/analyses/{analysis_id}/events")
async def stream_analysis_events(
    analysis_id: str,
    last_event_id: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    """Stream real backend execution events via Server-Sent Events (SSE)."""
    _get_record_or_404(db, analysis_id)
    return EventSourceResponse(event_bus.subscribe(analysis_id, last_event_id=last_event_id))
