"""Typed LangGraph state schema (`ScoutState`) with field-by-field documentation."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from app.schemas.models import (
    ClarificationQuestion,
    DataQualitySummary,
    DemandAnalysis,
    HiringRequest,
    JobPosting,
    MarketBrief,
    SalaryAnalysis,
    SearchPlan,
    SkillAnalysis,
)


def _merge_dicts(left: dict[str, str] | None, right: dict[str, str] | None) -> dict[str, str]:
    """Reducer that safely merges worker status updates from parallel branches."""
    merged = dict(left or {})
    if right:
        merged.update(right)
    return merged


def _append_unique(left: list[str] | None, right: list[str] | None) -> list[str]:
    """Reducer that appends unique log/warning/error messages without duplicating."""
    out = list(left or [])
    for item in right or []:
        if item and item not in out:
            out.append(item)
    return out


class BatchAnalysisResult(TypedDict):
    """Per-batch partial output produced by a parallel LangGraph `Send` worker."""

    batch_index: int
    posting_count: int
    skill_counts: dict[str, int]
    skill_categories: dict[str, str]
    skill_variants: dict[str, list[str]]
    skill_evidence: dict[str, list[str]]
    salary_observations: list[float]
    salary_evidence_ids: list[str]
    salary_excluded_invalid: int
    employer_counts: dict[str, int]
    remote_count: int
    posted_last_7_days: int
    posted_last_30_days: int
    recency_buckets: dict[str, int]
    url_present_count: int


class BatchWorkerState(TypedDict):
    """Input payload passed to a single parallel batch worker via `Send`."""

    batch_index: int
    batch_postings: list[JobPosting]
    target_currency: str
    required_skills: list[str]


class ScoutState(TypedDict, total=False):
    """Primary graph state shared across the Supervisor and all specialist workers.

    Field-by-field documentation:
    - analysis_id: Application UUID linking graph execution to DB records and SSE events.
    - thread_id: Stable LangGraph checkpoint thread identifier for interrupt/resume.
    - request: Validated HiringRequest from intake, updated after clarification answers.
    - is_request_clear: Routing flag deciding whether Step 2 pauses for user clarification.
    - clarification_questions: 1-3 targeted questions generated when the request is ambiguous.
    - clarification_answers: User answers injected via Command(resume=...).
    - clarification_reason: Why the request was flagged clear or ambiguous.
    - search_plan: Editable search strategy (titles, keywords, location, dates, target count).
    - search_plan_approved: True once human approves or edits the plan.
    - search_attempt: Current retrieval attempt counter (bounded to MAX_SEARCH_RETRIES + 1).
    - raw_postings: Uncleaned postings returned by the Adzuna tool (or labeled fixtures).
    - normalized_postings: Deduplicated, cleaned, relevance-filtered JobPosting records.
    - duplicates_removed: Count of duplicate postings stripped during cleaning.
    - irrelevant_filtered: Count of low-relevance postings removed during cleaning.
    - total_postings: Count of unique relevant postings in `normalized_postings`.
    - data_source: Source provenance tag ('adzuna' or 'mock_fixture').
    - analysis_batches: Partitioned posting batches when len(normalized_postings) > threshold.
    - batch_results: Reducer-accumulated partial results from parallel Send batch workers.
    - skills_analysis: Aggregated SkillAnalysis (each skill counted once per posting).
    - salary_analysis: Aggregated SalaryAnalysis (computed globally from raw observations).
    - demand_analysis: Aggregated DemandAnalysis (employers, recency, volume).
    - quality_analysis: DataQualitySummary scoring sample size, disclosure, recency, URL coverage.
    - confidence: Overall report confidence tag ('High' | 'Medium' | 'Low').
    - final_brief: Complete validated Pydantic MarketBrief.
    - markdown_report: Human-readable Markdown rendering of `final_brief`.
    - worker_statuses: Live per-worker status map merged across parallel branches.
    - current_stage: Human-readable stage label surfaced in API and SSE stream.
    - errors: Deduplicated fatal/non-fatal error messages accumulated with reducer.
    - warnings: Deduplicated caveats/limitations accumulated with reducer.
    - supervisor_decision: Latest routing decision chosen by the Supervisor.
    - metadata: Auxiliary flags (e.g., cached preferred currency from LangGraph Store).
    """

    analysis_id: str
    thread_id: str
    request: HiringRequest

    # Clarification (HITL Pause 1)
    is_request_clear: bool
    clarification_questions: list[ClarificationQuestion]
    clarification_answers: dict[str, str]
    clarification_reason: str

    # Search Planning (HITL Pause 2)
    search_plan: SearchPlan
    search_plan_approved: bool
    search_attempt: int

    # Retrieval & Cleaning
    raw_postings: list[dict[str, Any]]
    normalized_postings: list[JobPosting]
    duplicates_removed: int
    irrelevant_filtered: int
    total_postings: int
    data_source: str

    # Parallel Batch Processing (LangGraph Send)
    analysis_batches: list[list[JobPosting]]
    batch_results: Annotated[list[BatchAnalysisResult], operator.add]

    # Specialist Worker Outputs
    skills_analysis: SkillAnalysis
    salary_analysis: SalaryAnalysis
    demand_analysis: DemandAnalysis
    quality_analysis: DataQualitySummary
    confidence: str

    # Final Outputs
    final_brief: MarketBrief
    markdown_report: str

    # Observability & Resilience
    worker_statuses: Annotated[dict[str, str], _merge_dicts]
    current_stage: str
    errors: Annotated[list[str], _append_unique]
    warnings: Annotated[list[str], _append_unique]
    supervisor_decision: str
    metadata: dict[str, Any]
