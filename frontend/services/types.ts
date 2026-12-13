export type ConfidenceLevel = "High" | "Medium" | "Low";
export type HiringOutlook = "Favourable" | "Competitive" | "Hard to fill";
export type WorkMode = "remote" | "hybrid" | "onsite" | "any";
export type SeniorityLevel =
  | "intern"
  | "junior"
  | "mid"
  | "senior"
  | "lead"
  | "executive"
  | "unspecified";

export interface HiringRequest {
  role: string;
  location: string;
  seniority: SeniorityLevel;
  required_skills: string[];
  num_hires: number;
  work_mode: WorkMode;
  currency: string;
  salary_min?: number | null;
  salary_max?: number | null;
}

export interface ClarificationQuestion {
  id: string;
  question: string;
  reason: string;
  options: string[];
}

export interface SearchPlan {
  title_variants: string[];
  keywords: string[];
  location: string;
  country_code: string;
  date_range_days: number;
  target_postings: number;
  rationale: string;
  broadened: boolean;
}

export interface PendingInterrupt {
  type: "clarification" | "search_plan_approval";
  reason?: string;
  questions?: ClarificationQuestion[];
  search_plan?: SearchPlan;
}

export interface AnalysisStatusResponse {
  id: string;
  thread_id: string;
  status: string;
  current_stage: string;
  role: string;
  location: string;
  data_source: string;
  total_postings: number;
  search_attempts: number;
  pending_interrupt: PendingInterrupt | null;
  search_plan: SearchPlan | null;
  worker_statuses: Record<string, string>;
  warnings: string[];
  errors: string[];
  created_at: string;
  updated_at: string;
}

export interface SkillItem {
  name: string;
  category: string;
  count: number;
  percentage: number;
  merged_variants: string[];
  evidence_ids: string[];
}

export interface EmployerStat {
  company: string;
  posting_count: number;
  share_percentage: number;
}

export interface RecencyBucket {
  label: string;
  count: number;
  percentage: number;
}

export interface MarketInsight {
  category: string;
  title: string;
  finding: string;
  confidence: ConfidenceLevel;
  supporting_postings_count: number;
  evidence_ids: string[];
}

export interface EvidenceReference {
  posting_id: string;
  source_id: string;
  title: string;
  company: string;
  url: string;
  salary_display: string | null;
}

export interface MarketBrief {
  analysis_id: string;
  role: string;
  location: string;
  summary: string;
  hiring_outlook: HiringOutlook;
  outlook_reason: string;
  overall_confidence: ConfidenceLevel;
  demand: {
    unique_postings: number;
    raw_postings_fetched: number;
    duplicates_removed: number;
    irrelevant_filtered: number;
    top_employers: EmployerStat[];
    recency_distribution: RecencyBucket[];
    posted_last_7_days: number;
    posted_last_30_days: number;
    remote_share_percentage: number;
  };
  compensation: {
    currency: string;
    period: string;
    total_postings: number;
    postings_with_salary: number;
    disclosure_percentage: number;
    min_salary: number | null;
    p25_salary: number | null;
    median_salary: number | null;
    p75_salary: number | null;
    max_salary: number | null;
    excluded_invalid_count: number;
    notes: string[];
  };
  skills: {
    total_postings_analyzed: number;
    unique_skills_found: number;
    top_skills: SkillItem[];
  };
  quality: {
    sample_size_score: number;
    salary_disclosure_score: number;
    recency_score: number;
    url_coverage_score: number;
    overall_score: number;
    overall_confidence: ConfidenceLevel;
    rationale: string;
    flags: string[];
  };
  insights: MarketInsight[];
  recommendations: {
    suggested_job_title: string;
    salary_band_recommendation: string;
    lead_skills: string[];
    sourcing_notes: string[];
  };
  evidence: EvidenceReference[];
  run_notes: {
    clarification_questions: ClarificationQuestion[];
    clarification_answers: Record<string, string>;
    search_attempts: number;
    batches_processed: number;
    parallel_mode: boolean;
    raw_postings_fetched: number;
    unique_postings_analyzed: number;
    data_source: string;
    llm_provider: string;
    assumptions: string[];
    limitations: string[];
    warnings: string[];
    errors: string[];
    generated_at: string;
  };
}

export interface AnalysisReportResponse {
  id: string;
  status: string;
  brief: MarketBrief;
  markdown_report: string;
}

export interface ExecutionEvent {
  id: number;
  type: string;
  timestamp: string;
  data: {
    stage?: string;
    message?: string;
    worker?: string;
    status?: string;
    [key: string]: unknown;
  };
}

export interface ProviderStatus {
  name: string;
  enabled: boolean;
  configured: boolean;
  auth_required: boolean;
  cost_tier: string;
  supported_regions: string[];
  successful_requests: number;
  failed_requests: number;
  rate_limit_hits: number;
  avg_latency_ms: number;
  credits_consumed: number;
  records_returned: number;
  unique_records_contributed: number;
  last_successful_at: string | null;
  last_error: string | null;
}
