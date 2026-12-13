# Talent Market Scout — Architecture & One-Page Write-Up

## System Architecture

```mermaid
flowchart TD
    START([START]) --> INTAKE[intake: normalize request + Store prefs]
    INTAKE --> VALIDATE[validate_request: clarity check]
    VALIDATE -->|is_request_clear == false| CLARIFY["clarify: interrupt() pause"]
    CLARIFY -->|Command resume| PLANNER[search_planner: draft SearchPlan]
    VALIDATE -->|is_request_clear == true| PLANNER
    PLANNER --> APPROVE["approve_search_plan: interrupt() pause"]
    APPROVE -->|Command resume| RETRIEVE["job_retrieval: @tool search_adzuna_jobs"]
    RETRIEVE --> CLEAN[data_cleaning: dedupe + salary norm + filter]
    CLEAN -->|"count < threshold & retries < 2"| BROADEN[broaden_search: widen window/location]
    BROADEN --> RETRIEVE
    CLEAN -->|"enough postings or retries exhausted"| PREP[prepare_batches: split >200 into ~50]
    PREP -->|LangGraph Send| WORKER[analyze_batch_worker: skills, salary obs, demand]
    WORKER -->|reducer merge| AGG[aggregate_results: exact global percentiles]
    AGG --> SUPVAL[supervisor_validation: completeness check]
    SUPVAL --> REPORT[report_generation: Pydantic MarketBrief + MD]
    REPORT --> END([END])
```

## Key Design Decisions

### 1. Graph Structure & State Design (`ScoutState`)
We deliberately built a **modular monolith** around a single parent LangGraph `StateGraph` rather than microservices or autonomous free-form agents. All state lives in the typed `ScoutState` schema:
- **Intake & HITL:** `request`, `is_request_clear`, `clarification_questions`, `clarification_answers`, `clarification_reason`
- **Search Loop:** `search_plan`, `search_plan_approved`, `search_attempt`
- **Data Pipeline:** `raw_postings`, `normalized_postings`, `duplicates_removed`, `irrelevant_filtered`, `total_postings`, `data_source`
- **Parallel Fan-Out:** `analysis_batches`, `batch_results` (accumulated via `operator.add`)
- **Outputs & Telemetry:** `skills_analysis`, `salary_analysis`, `demand_analysis`, `quality_analysis`, `confidence`, `final_brief`, `markdown_report`, `worker_statuses` (merged via `_merge_dicts`), `errors` / `warnings` (deduplicated via `_append_unique`).

**Why Python for numbers and LLMs only for semantics?** Asking an LLM to compute medians, percentages, or deduplication across 200+ postings introduces hallucinations, latency, and token cost. Deterministic Python/NumPy guarantees every statistic is exact, auditable, and traceable to underlying job posting IDs.

### 2. Human-in-the-Loop (HITL)
Two explicit `interrupt()` pauses suspend graph execution cleanly onto a `thread_id`-keyed checkpointer (`MemorySaver` by default, swap-ready for `PostgresSaver`):
1. **Clarification Pause:** Triggered automatically when the request is ambiguous (e.g., `"Engineer, Texas"`). Resumes with `Command(resume={"type": "clarification", "answers": ...})`, updating `HiringRequest` in state.
2. **Search Plan Approval Pause:** Surfaces the generated title variants, location, date window, and target posting count so a CSM can approve or refine before spending API quota.

### 3. Parallel Processing (>200 Postings)
When `len(normalized_postings) > 200`, `prepare_batches` partitions postings into ~50-item chunks and dispatches them via LangGraph's `Send` API. Each worker extracts raw salary observations and per-posting skill counts. `aggregate_results` merges raw salary observations **before** running `np.median` / `np.percentile` — never averaging batch medians.

### 4. Failure Modes & Honest Limitations
- **Broad/ambiguous titles outside heuristic list:** If an LLM key is missing, very unusual vague titles may slip past rule checks and trigger a wider search.
- **Unlisted salaries:** Some markets disclose pay on <20% of listings; we report `0.0%` or the low sample size honestly with a `Low` confidence tag rather than estimating.
- **Static FX rates:** Cross-currency normalization uses static reference rates rather than a live FX feed.
- **Skill dictionary coverage:** Rare domain tools not listed in `SKILL_SYNONYMS` are only captured if added to `required_skills`.
- **In-memory checkpointer default:** Restarting the backend resets `MemorySaver` threads (application reports remain persisted in SQLAlchemy DB). Enabling `CHECKPOINTER_BACKEND=postgres` resolves this for multi-instance deployment.

### 5. What's Next
- Enable `PostgresSaver` checkpoint persistence and Redis/Celery background execution for very large batch runs.
- Live FX rate caching and LLM-assisted discovery of emerging skill synonyms with human review.
- Historical trend tracking across repeated runs for the same role/location pair.
- Automated evaluation harness wired into CI with golden live-snapshot regression fixtures.
