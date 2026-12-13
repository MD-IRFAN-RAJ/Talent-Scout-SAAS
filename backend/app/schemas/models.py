"""Pydantic data contracts shared across LangGraph nodes, analytics, and FastAPI."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ConfidenceLevel = Literal["High", "Medium", "Low"]
HiringOutlook = Literal["Favourable", "Competitive", "Hard to fill"]
WorkMode = Literal["remote", "hybrid", "onsite", "any"]
SalaryPeriod = Literal["annual", "monthly", "hourly", "unknown"]
SeniorityLevel = Literal["intern", "junior", "mid", "senior", "lead", "executive", "unspecified"]


class HiringRequest(BaseModel):
    """Normalized intake request submitted by a user or Customer Success Manager."""

    model_config = ConfigDict(str_strip_whitespace=True)

    role: str = Field(..., min_length=1, max_length=200, description="Target job title or role")
    location: str = Field(..., min_length=1, max_length=200, description="Target city, region, or country")
    seniority: SeniorityLevel = Field(default="unspecified", description="Desired seniority band")
    required_skills: list[str] = Field(default_factory=list, description="Must-have skills specified by client")
    num_hires: int = Field(default=1, ge=1, le=500, description="Number of open positions to fill")
    work_mode: WorkMode = Field(default="any", description="Remote, hybrid, onsite, or any")
    currency: str = Field(default="USD", min_length=3, max_length=3, description="Preferred 3-letter ISO currency")
    salary_min: float | None = Field(default=None, ge=0, description="Optional target minimum annual salary")
    salary_max: float | None = Field(default=None, ge=0, description="Optional target maximum annual salary")
    user_id: str = Field(default="default", description="Optional user identifier for preference memory")


class ClarificationQuestion(BaseModel):
    """A single targeted human-in-the-loop question for an ambiguous request."""

    id: str = Field(..., description="Stable key such as 'role_specialization' or 'city_scope'")
    question: str = Field(..., description="Concise question presented to the user")
    reason: str = Field(..., description="Why this clarification improves search quality")
    options: list[str] = Field(default_factory=list, description="Optional suggested quick-reply answers")


class ClarificationCheck(BaseModel):
    """Structured LLM/rule decision on whether a HiringRequest is clear enough to search."""

    is_clear: bool = Field(..., description="True when role and location are specific enough")
    reasoning: str = Field(..., description="Brief explanation of the clarity judgment")
    questions: list[ClarificationQuestion] = Field(
        default_factory=list,
        max_length=3,
        description="1-3 targeted questions when is_clear is False",
    )


class SearchPlan(BaseModel):
    """Editable search strategy drafted before calling the Adzuna Jobs API."""

    title_variants: list[str] = Field(..., min_length=1, max_length=8, description="Job title query variations")
    keywords: list[str] = Field(default_factory=list, description="Supporting keywords / skills")
    location: str = Field(..., description="Primary geographic search string")
    country_code: str = Field(default="us", min_length=2, max_length=2, description="Adzuna 2-letter country code")
    date_range_days: int = Field(default=30, ge=7, le=180, description="Maximum posting age in days")
    target_postings: int = Field(default=100, ge=10, le=500, description="Desired number of unique postings")
    rationale: str = Field(default="", description="Why these variants and bounds were chosen")
    broadened: bool = Field(default=False, description="True if expanded during a retry loop")


class JobPosting(BaseModel):
    """Canonical normalized job posting record preserved with cross-provider provenance."""

    id: str = Field(..., description="Deterministic internal ID for evidence referencing")
    source_id: str = Field(..., description="Original source identifier")
    source: str = Field(default="adzuna", description="Primary data source provider name")
    title: str
    company: str
    location: str
    description: str = ""
    url: str = ""
    posted_at: str | None = Field(default=None, description="ISO-8601 UTC timestamp string when valid")
    retrieved_at: str | None = Field(default=None, description="ISO-8601 UTC timestamp when fetched")
    salary_min_raw: float | None = None
    salary_max_raw: float | None = None
    salary_period_raw: SalaryPeriod = "unknown"
    salary_currency_raw: str = "USD"
    salary_min_annual: float | None = None
    salary_max_annual: float | None = None
    salary_currency: str = "USD"
    salary_disclosed: bool = False
    is_remote: bool = False
    skills: list[str] = Field(default_factory=list, description="Canonical skill names found in this posting")
    relevance_score: float = Field(default=1.0, ge=0.0, le=1.0)
    dedupe_key: str = ""
    source_metadata: dict[str, Any] = Field(default_factory=dict, description="Provider-specific metadata")
    source_observations: list[dict[str, str]] = Field(
        default_factory=list,
        description="All provider observations merged into this unique posting",
    )


class SkillItem(BaseModel):
    """Aggregated demand count for a single canonical skill."""

    name: str
    category: Literal["technical", "non_technical", "domain"] = "technical"
    count: int = Field(..., ge=1, description="Unique postings mentioning this skill (once per posting)")
    percentage: float = Field(..., ge=0.0, le=100.0, description="Share of analyzed postings")
    merged_variants: list[str] = Field(default_factory=list, description="Raw aliases merged into this skill")
    evidence_ids: list[str] = Field(default_factory=list, description="Sample posting IDs evidencing this skill")


class SkillAnalysis(BaseModel):
    """Output of the Skills Analysis Worker."""

    total_postings_analyzed: int = 0
    unique_skills_found: int = 0
    top_skills: list[SkillItem] = Field(default_factory=list)
    technical_skills: list[SkillItem] = Field(default_factory=list)
    non_technical_skills: list[SkillItem] = Field(default_factory=list)


class SalaryAnalysis(BaseModel):
    """Output of the deterministic Salary Analysis Worker."""

    currency: str = "USD"
    period: Literal["annual"] = "annual"
    total_postings: int = 0
    postings_with_salary: int = 0
    disclosure_percentage: float = 0.0
    min_salary: float | None = None
    p25_salary: float | None = None
    median_salary: float | None = None
    p75_salary: float | None = None
    max_salary: float | None = None
    excluded_invalid_count: int = 0
    notes: list[str] = Field(default_factory=list)
    observations: list[float] = Field(
        default_factory=list,
        description="Normalized annual midpoint observations retained for accurate global merging",
    )
    evidence_ids: list[str] = Field(default_factory=list)


class EmployerStat(BaseModel):
    """Hiring employer volume statistic."""

    company: str
    posting_count: int
    share_percentage: float


class RecencyBucket(BaseModel):
    """Posting freshness breakdown."""

    label: str
    count: int
    percentage: float


class DemandAnalysis(BaseModel):
    """Output of the Demand Analysis Worker."""

    unique_postings: int = 0
    raw_postings_fetched: int = 0
    duplicates_removed: int = 0
    irrelevant_filtered: int = 0
    top_employers: list[EmployerStat] = Field(default_factory=list)
    recency_distribution: list[RecencyBucket] = Field(default_factory=list)
    posted_last_7_days: int = 0
    posted_last_30_days: int = 0
    remote_share_percentage: float = 0.0
    evidence_ids: list[str] = Field(default_factory=list)


class DataQualitySummary(BaseModel):
    """Output of the Quality Analysis Worker."""

    sample_size_score: float = Field(ge=0.0, le=1.0, default=0.0)
    salary_disclosure_score: float = Field(ge=0.0, le=1.0, default=0.0)
    recency_score: float = Field(ge=0.0, le=1.0, default=0.0)
    url_coverage_score: float = Field(ge=0.0, le=1.0, default=0.0)
    overall_score: float = Field(ge=0.0, le=1.0, default=0.0)
    overall_confidence: ConfidenceLevel = "Low"
    rationale: str = ""
    flags: list[str] = Field(default_factory=list)


class EvidenceReference(BaseModel):
    """Traceable link back to an underlying real job posting."""

    posting_id: str
    source_id: str
    title: str
    company: str
    url: str
    salary_display: str | None = None


class MarketInsight(BaseModel):
    """Single evidence-backed finding with an explicit confidence tag."""

    category: Literal["demand", "compensation", "skills", "employers", "quality"]
    title: str
    finding: str
    confidence: ConfidenceLevel
    supporting_postings_count: int = Field(ge=0)
    evidence_ids: list[str] = Field(default_factory=list)


class Recommendation(BaseModel):
    """Actionable campaign recommendation for a Joveo CSM."""

    suggested_job_title: str
    salary_band_recommendation: str
    lead_skills: list[str] = Field(default_factory=list)
    sourcing_notes: list[str] = Field(default_factory=list)


class RunNotes(BaseModel):
    """Transparent audit trail of how the brief was produced."""

    clarification_questions: list[ClarificationQuestion] = Field(default_factory=list)
    clarification_answers: dict[str, str] = Field(default_factory=dict)
    search_attempts: int = 1
    batches_processed: int = 1
    parallel_mode: bool = False
    raw_postings_fetched: int = 0
    unique_postings_analyzed: int = 0
    data_source: str = "adzuna"
    llm_provider: str = "gemini"
    assumptions: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    generated_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class MarketBrief(BaseModel):
    """Final structured Talent Market Brief returned as JSON and rendered to Markdown."""

    analysis_id: str
    role: str
    location: str
    summary: str = Field(..., description="2-3 sentence executive summary")
    hiring_outlook: HiringOutlook
    outlook_reason: str = Field(..., description="One-line explanation for the hiring outlook")
    overall_confidence: ConfidenceLevel
    demand: DemandAnalysis
    compensation: SalaryAnalysis
    skills: SkillAnalysis
    quality: DataQualitySummary
    insights: list[MarketInsight] = Field(default_factory=list)
    recommendations: Recommendation
    evidence: list[EvidenceReference] = Field(default_factory=list)
    run_notes: RunNotes


class NarrativeSynthesisOutput(BaseModel):
    """Subset of the brief generated by the capable LLM (never raw numbers)."""

    summary: str = Field(..., description="2-3 crisp sentences grounded ONLY in provided stats")
    hiring_outlook: HiringOutlook
    outlook_reason: str = Field(..., description="One concise line justifying the outlook")
    suggested_job_title: str
    sourcing_notes: list[str] = Field(default_factory=list, max_length=5)
    additional_assumptions: list[str] = Field(default_factory=list, max_length=4)


# --- API Request/Response Models ---


class CreateAnalysisResponse(BaseModel):
    id: str
    thread_id: str
    status: str
    current_stage: str
    pending_interrupt: dict[str, Any] | None = None


class ResumeAnalysisRequest(BaseModel):
    type: Literal["clarification", "search_plan_approval"]
    answers: dict[str, str] = Field(default_factory=dict)
    approved: bool = True
    search_plan: SearchPlan | None = None


class AnalysisStatusResponse(BaseModel):
    id: str
    thread_id: str
    status: str
    current_stage: str
    role: str
    location: str
    data_source: str
    total_postings: int
    search_attempts: int
    pending_interrupt: dict[str, Any] | None = None
    search_plan: SearchPlan | None = None
    worker_statuses: dict[str, str] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class AnalysisReportResponse(BaseModel):
    id: str
    status: str
    brief: MarketBrief
    markdown_report: str
