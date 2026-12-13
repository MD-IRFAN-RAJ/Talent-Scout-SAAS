"""Orchestration service connecting FastAPI endpoints, LangGraph, and SQLAlchemy DB."""

from __future__ import annotations

import uuid
from typing import Any

from langgraph.types import Command
from sqlalchemy.orm import Session

from app.agent.graph import get_scout_graph
from app.core.events import event_bus
from app.core.logging import get_logger
from app.core.database import AnalysisRecord, JobPostingRecord
from app.schemas.models import (
    HiringRequest,
    JobPosting,
    MarketBrief,
    ResumeAnalysisRequest,
    SearchPlan,
)

logger = get_logger(__name__)


def _extract_interrupt(snapshot: Any) -> dict[str, Any] | None:
    """Extract the first pending LangGraph interrupt payload if execution is paused."""
    tasks = getattr(snapshot, "tasks", None) or []
    for task in tasks:
        interrupts = getattr(task, "interrupts", None) or []
        if interrupts:
            val = interrupts[0].value
            if isinstance(val, dict):
                return val
            return {"type": "clarification", "payload": val}
    return None


def _persist_postings(db: Session, analysis_id: str, postings: list[JobPosting]) -> None:
    """Replace stored postings for an analysis run."""
    db.query(JobPostingRecord).filter(JobPostingRecord.analysis_id == analysis_id).delete()
    for p in postings:
        db.add(
            JobPostingRecord(
                id=f"{analysis_id[:8]}-{p.id}",
                analysis_id=analysis_id,
                source_id=p.source_id,
                source=p.source,
                title=p.title,
                company=p.company,
                location=p.location,
                description=p.description,
                url=p.url,
                posted_at=p.posted_at,
                salary_min_annual=p.salary_min_annual,
                salary_max_annual=p.salary_max_annual,
                salary_currency=p.salary_currency,
                salary_disclosed=p.salary_disclosed,
                is_remote=p.is_remote,
                skills_json=p.skills,
            )
        )


def _sync_record_from_state(db: Session, record: AnalysisRecord, config: dict[str, Any]) -> None:
    """Sync DB record status, interrupts, plan, postings, and report from graph snapshot."""
    graph = get_scout_graph()
    snapshot = graph.get_state(config)
    values: dict[str, Any] = snapshot.values or {}
    pending = _extract_interrupt(snapshot)

    req_obj = values.get("request")
    if isinstance(req_obj, HiringRequest):
        record.role = req_obj.role
        record.location = req_obj.location
        record.request_json = req_obj.model_dump()

    plan_obj = values.get("search_plan")
    if isinstance(plan_obj, SearchPlan):
        record.search_plan_json = plan_obj.model_dump()

    record.current_stage = str(values.get("current_stage") or record.current_stage)
    record.data_source = str(values.get("data_source") or record.data_source)
    record.total_postings = int(values.get("total_postings") or 0)
    record.search_attempts = int(values.get("search_attempt") or 0)
    record.warnings_json = list(values.get("warnings") or [])
    record.errors_json = list(values.get("errors") or [])
    record.worker_statuses_json = dict(values.get("worker_statuses") or {})
    record.pending_interrupt = pending

    brief_obj = values.get("final_brief")
    if pending is not None:
        record.status = "awaiting_input"
    elif isinstance(brief_obj, MarketBrief):
        record.status = "completed"
        record.current_stage = "completed"
        record.brief_json = brief_obj.model_dump()
        record.markdown_report = values.get("markdown_report")
        record.run_notes_json = brief_obj.run_notes.model_dump()
        norm_postings = values.get("normalized_postings") or []
        _persist_postings(db, record.id, norm_postings)
    else:
        record.status = "completed" if not snapshot.next else "running"

    db.commit()
    db.refresh(record)


def start_analysis(db: Session, request: HiringRequest) -> AnalysisRecord:
    """Create a new analysis record and run the LangGraph workflow until pause or completion."""
    analysis_id = str(uuid.uuid4())
    thread_id = f"thread-{analysis_id}"

    record = AnalysisRecord(
        id=analysis_id,
        thread_id=thread_id,
        status="running",
        current_stage="intake",
        role=request.role,
        location=request.location,
        request_json=request.model_dump(),
        worker_statuses_json={"intake": "running"},
    )
    db.add(record)
    db.commit()
    db.refresh(record)

    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {
        "analysis_id": analysis_id,
        "thread_id": thread_id,
        "request": request,
        "worker_statuses": {},
        "errors": [],
        "warnings": [],
    }

    graph = get_scout_graph()
    try:
        graph.invoke(initial_state, config=config)
        _sync_record_from_state(db, record, config)
    except Exception as exc:
        logger.exception("Analysis %s failed during initial run", analysis_id)
        record.status = "failed"
        record.errors_json = [str(exc)]
        db.commit()
        db.refresh(record)
        event_bus.publish(analysis_id, "failed", {"stage": "error", "message": str(exc)})

    return record


def resume_analysis(
    db: Session, record: AnalysisRecord, payload: ResumeAnalysisRequest
) -> AnalysisRecord:
    """Resume a paused LangGraph execution with `Command(resume=...)`."""
    config = {"configurable": {"thread_id": record.thread_id}}
    resume_value: dict[str, Any] = {"type": payload.type}
    if payload.type == "clarification":
        resume_value["answers"] = payload.answers
    else:
        resume_value["approved"] = payload.approved
        if payload.search_plan is not None:
            resume_value["search_plan"] = payload.search_plan.model_dump()

    record.status = "running"
    record.pending_interrupt = None
    db.commit()

    graph = get_scout_graph()
    try:
        graph.invoke(Command(resume=resume_value), config=config)
        _sync_record_from_state(db, record, config)
    except Exception as exc:
        logger.exception("Analysis %s failed during resume", record.id)
        record.status = "failed"
        errs = list(record.errors_json or [])
        errs.append(str(exc))
        record.errors_json = errs
        db.commit()
        db.refresh(record)
        event_bus.publish(record.id, "failed", {"stage": "error", "message": str(exc)})

    return record
