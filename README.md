# Talent Market Scout

**A Supervisor-Orchestrated, Human-in-the-Loop (HITL), Parallel AI Workflow System** built with **LangGraph**, **LangChain**, **FastAPI**, **PostgreSQL/SQLite**, and **Next.js**.

It transforms any arbitrary hiring requirement (e.g., `"Data Analyst, Bangalore"` or `"Engineer, Texas"`) into an **evidence-backed Talent Market Brief** containing hiring volume, top employers, salary percentiles, canonical skill demand, confidence tags, a single hiring outlook classification, and traceable source URLs — ready for a **Joveo Customer Success Manager (CSM)** to share with a client.

---

## Table of Contents

1. [Why This Exists & Core Design Principles](#why-this-exists--core-design-principles)
2. [System Architecture](#system-architecture)
3. [LangGraph Workflow Diagram (Every Node & Edge)](#langgraph-workflow-diagram-every-node--edge)
4. [Node-by-Node Reference](#node-by-node-reference)
5. [Edge & Routing Reference](#edge--routing-reference)
6. [Typed State Schema (`ScoutState`)](#typed-state-schema-scoutstate)
7. [Multi-Source Job Data Providers](#multi-source-job-data-providers)
8. [Cross-Provider Deduplication & Analytics Guarantees](#cross-provider-deduplication--analytics-guarantees)
9. [API Endpoints](#api-endpoints)
10. [Repository Structure](#repository-structure)
11. [Setup & Running Locally](#setup--running-locally)
12. [Testing & Sample Runs](#testing--sample-runs)
13. [Failure Modes, Trade-Offs & Known Limitations](#failure-modes-trade-offs--known-limitations)
14. [Security Notes](#security-notes)

---

## Why This Exists & Core Design Principles

Launching a recruitment advertising campaign always starts with the same client questions: *How competitive is this role in this location? What should we pay? Which skills should the job description lead with?* Answering these manually takes hours per role and rarely carries traceable evidence.

**Key Architectural Principles:**

- **Modular Monolith, Not Over-Engineered Microservices:** A single parent LangGraph `StateGraph` orchestrated by FastAPI delivers explicit control flow, simple local execution, and easy horizontal extraction later.
- **Deterministic Python for Every Number; LLMs Only for Semantics:** Asking an LLM to compute medians, percentiles, deduplication, or skill counts across 200+ postings causes hallucinations, latency, and unnecessary token cost. All math runs in **Python / NumPy**; LLMs handle only ambiguity checks, search planning, tool calling, and executive prose.
- **Graceful Degradation by Default:** If an LLM returns malformed output or a model endpoint fails, the workflow retries once on a fallback tier and falls back cleanly to deterministic logic. If one job provider fails, healthy providers still complete the run and surface a non-blocking warning popup.
- **Traceable Evidence Over Black-Box Claims:** Every statistic traces back to deduplicated `JobPosting` records and original source URLs. Missing salaries are reported honestly as missing — never fabricated.

---

## System Architecture

![Talent Market Scout System Architecture](docs/images/system-architecture.jpg)

| Layer | Technology | Responsibility |
| --- | --- | --- |
| **Frontend** | Next.js 14, TypeScript, Tailwind CSS, Recharts | 3-screen SaaS UI (`NewAnalysisForm`, `ExecutionView`, `ReportView`), collapsible `DataSourcesPanel`, `WaitingExperience` (musical equalizer loader + optional Web Audio chime), and dismissible `NoticePopup`. |
| **Backend API** | FastAPI, Pydantic v2, SSE (`sse-starlette`) | REST lifecycle endpoints, real-time execution event streaming (`/events`), and non-secret provider health monitoring (`/api/providers`). |
| **Orchestration** | LangGraph `StateGraph` + LangChain `@tool` | Explicit workflow state, conditional routing, two `interrupt()` HITL pauses, bounded retry loop, and parallel `Send()` batch analysis. |
| **Job Data Layer** | Async `httpx` + `ProviderRegistry` | 8 independent provider adapters with regional source selection, bounded concurrency, fail-fast HTTP 4xx handling, and latency/error telemetry. |
| **LLM Routing** | Configurable Factory (`gemini` / `openai` / `mock`) | Separate `fast` and `smart` tier configs with Pydantic structured outputs and automatic fallback. Defaults to `gemini-3.8-flash`. |
| **Persistence** | SQLAlchemy 2.0 (SQLite local / PostgreSQL prod) | Application data (`analyses`, `job_postings`) kept **strictly separate** from LangGraph execution checkpoints (`MemorySaver`, swap-ready for `PostgresSaver`) and long-term user preferences (`InMemoryStore`). |

---

## LangGraph Workflow Diagram (Every Node & Edge)

![Talent Market Scout LangGraph StateGraph Workflow](docs/images/langgraph-workflow.jpg)

---

## Node-by-Node Reference

Every node below corresponds 1-to-1 with `backend/app/agent/nodes.py` and `backend/app/agent/graph.py`:

| Node | Mode | What It Does | Key State Fields Updated |
| --- | --- | --- | --- |
| **`START`** | System | Entry point invoked with initial `ScoutState` and stable `thread_id`. | — |
| **`intake`** | Deterministic | Validates `HiringRequest`, reads/writes preferred currency in LangGraph `InMemoryStore`, and infers local currency for non-US locations when left at default `USD`. | `request`, `search_attempt`, `current_stage`, `worker_statuses` |
| **`validate_request`** | Rule + Fast LLM | Checks whether role and location are specific enough to search (e.g., flags `"Engineer, Texas"` as ambiguous, passes `"Data Analyst, Bangalore"`). Generates 1–3 targeted `ClarificationQuestion`s when unclear. | `is_request_clear`, `clarification_questions`, `clarification_reason`, `supervisor_decision` |
| **`clarify`** | **HITL `interrupt()`** | Pauses graph execution, persists state to checkpointer, and emits SSE `interrupt`. On `Command(resume=...)`, applies user answers back into `HiringRequest` and marks the request clear. | `request`, `clarification_answers`, `is_request_clear` |
| **`search_planner`** | Smart LLM + Fallback | Drafts an editable `SearchPlan` (2–4 title variants, keywords, location, Adzuna/region country code, `date_range_days`, `target_postings`). | `search_plan`, `current_stage` |
| **`approve_search_plan`** | **HITL `interrupt()`** | Second pause allowing the CSM to approve or live-edit title variants, location, date window, or target posting count before spending provider quota. | `search_plan`, `search_plan_approved` |
| **`job_retrieval`** | Tool Calling + Multi-Source Registry | Attempts LangChain `@tool` calling (`search_adzuna_jobs`) when LLM credentials exist; guarantees variant coverage via `ProviderRegistry` concurrent retrieval across selected enabled providers (or clearly labeled `mock_fixture` when `USE_MOCK_JOBS=true`). | `raw_postings`, `search_attempt`, `data_source`, `warnings`, `errors` |
| **`data_cleaning`** | Deterministic | Normalizes text/companies/locations/dates, deduplicates across providers while preserving all `source_observations`, converts hourly/monthly/annual pay & FX, excludes invalid/predicted salaries, filters low-relevance roles, and records per-provider unique contribution metrics. | `normalized_postings`, `total_postings`, `duplicates_removed`, `irrelevant_filtered` |
| **`broaden_search`** | Deterministic | Triggered only when postings fall below `MIN_POSTINGS_THRESHOLD` and retries `< 2`. Widens `date_range_days` (+30d), strips seniority adjectives, and on retry #2 widens city to parent region/state. | `search_plan`, `warnings` |
| **`prepare_batches`** | Deterministic | Partitions `normalized_postings` into chunks of ~50 when `len > 200` (`PARALLEL_BATCH_THRESHOLD`); otherwise keeps a single batch so both paths share identical logic. | `analysis_batches`, `worker_statuses` |
| **`analyze_batch_worker`** | Parallel (`Send`) | Processes one batch: extracts canonical skills (**counted once per posting**), collects raw annual salary midpoint observations, counts employers, recency buckets, remote flags, and URL coverage. | `batch_results` (via `operator.add` reducer) |
| **`aggregate_results`** | Deterministic (NumPy) | Merges all batch outputs globally. **Computes exact global median, P25, P75, min, max from merged raw observations** (never averages batch medians). Computes quality score & confidence tag (`High` / `Medium` / `Low`). | `skills_analysis`, `salary_analysis`, `demand_analysis`, `quality_analysis`, `confidence` |
| **`supervisor_validation`** | Deterministic | Checks output completeness, records caveats if sample is zero or retry cap (2 retries) was reached, and gates report generation. | `warnings`, `supervisor_decision` |
| **`report_generation`** | Smart LLM (prose only) + Pydantic | Builds the validated `MarketBrief` (all numbers injected from Python; LLM optionally writes executive summary, hiring outlook reason, and title suggestion) and renders Markdown report. Emits SSE `completed`. | `final_brief`, `markdown_report`, `current_stage` |
| **`END`** | System | Terminal state synced to SQLAlchemy DB (`analyses` + `job_postings`). | — |

---

## Edge & Routing Reference

| From | To | Edge Type | Condition / Behavior |
| --- | --- | --- | --- |
| `START` | `intake` | Static | Always starts here. |
| `intake` | `validate_request` | Static | Always validates clarity next. |
| `validate_request` | `clarify` | **Conditional** (`route_after_validation`) | `is_request_clear == False` (ambiguous request). |
| `validate_request` | `search_planner` | **Conditional** (`route_after_validation`) | `is_request_clear == True` (skips clarification pause). |
| `clarify` | `search_planner` | Static (post-resume) | Continues after `Command(resume=...)`. |
| `search_planner` | `approve_search_plan` | Static | Always surfaces plan for review/edit. |
| `approve_search_plan` | `job_retrieval` | Static (post-resume) | Continues after approval or edits. |
| `job_retrieval` | `data_cleaning` | Static | Always cleans and deduplicates raw rows. |
| `data_cleaning` | `broaden_search` | **Conditional** (`route_after_cleaning`) | `total_postings < MIN_POSTINGS_THRESHOLD` AND `search_attempt < 1 + MAX_SEARCH_RETRIES` AND no fatal errors. |
| `broaden_search` | `job_retrieval` | Loop Edge | Re-fetches with widened criteria (**max 2 retries = 3 total attempts**). |
| `data_cleaning` | `prepare_batches` | **Conditional** (`route_after_cleaning`) | Enough postings found, retry limit exhausted, or credentials missing. |
| `prepare_batches` | `analyze_batch_worker` | **`Send()` Fan-Out** (`dispatch_parallel_batches`) | Dispatches 1 `Send` per batch (~50 postings each when `> 200`). |
| `analyze_batch_worker` | `aggregate_results` | Fan-In (Reducer) | LangGraph merges `batch_results` via `operator.add`. |
| `aggregate_results` | `supervisor_validation` | Static | Validates completeness. |
| `supervisor_validation` | `report_generation` | Static | Generates final JSON + Markdown brief. |
| `report_generation` | `END` | Static | Terminates run. |

---

## Typed State Schema (`ScoutState`)

Defined in [`backend/app/agent/state.py`](backend/app/agent/state.py):

- **Identity & Request:** `analysis_id`, `thread_id`, `request` (`HiringRequest`)
- **Clarification (Pause 1):** `is_request_clear`, `clarification_questions`, `clarification_answers`, `clarification_reason`
- **Search Planning (Pause 2):** `search_plan` (`SearchPlan`), `search_plan_approved`, `search_attempt`
- **Retrieval & Cleaning:** `raw_postings`, `normalized_postings` (`list[JobPosting]`), `duplicates_removed`, `irrelevant_filtered`, `total_postings`, `data_source`
- **Parallel Batching:** `analysis_batches`, `batch_results: Annotated[list[BatchAnalysisResult], operator.add]`
- **Specialist Outputs:** `skills_analysis`, `salary_analysis`, `demand_analysis`, `quality_analysis`, `confidence`
- **Final Deliverables:** `final_brief` (`MarketBrief`), `markdown_report`
- **Observability (Parallel-Safe Reducers):** `worker_statuses` (`_merge_dicts`), `errors` (`_append_unique`), `warnings` (`_append_unique`), `current_stage`, `supervisor_decision`, `metadata`

---

## Multi-Source Job Data Providers

All credentials are centralized in **`backend/.env`** and validated by Pydantic Settings in [`backend/app/core/config.py`](backend/app/core/config.py). No adapter reads `os.environ` directly.

| Provider | Env Variables | Auth Mechanism | Regions | Cost Tier |
| --- | --- | --- | --- | --- |
| **IndianAPI** | `INDIANAPI_ENABLED`, `INDIANAPI_API_KEY`, `INDIANAPI_BASE_URL` | `X-Api-Key` header | `in` | Paid / freemium |
| **Mantiks** | `MANTIKS_ENABLED`, `MANTIKS_API_KEY`, `MANTIKS_BASE_URL` | `X-API-KEY` header | `in`, `global` | Credit-based |
| **Apify** | `APIFY_ENABLED`, `APIFY_API_TOKEN`, `APIFY_BASE_URL`, `APIFY_ACTOR_ID` | `Authorization: Bearer` | `global` | Compute credits |
| **SerpApi** | `SERPAPI_ENABLED`, `SERPAPI_API_KEY`, `SERPAPI_BASE_URL` | `api_key` query param | `global` | Paid / freemium |
| **CoreSignal** | `CORESIGNAL_ENABLED`, `CORESIGNAL_API_KEY`, `CORESIGNAL_BASE_URL` | `apikey` header | `global` | Enterprise credits |
| **RapidAPI** | `RAPIDAPI_ENABLED`, `RAPIDAPI_KEY`, `RAPIDAPI_HOST`, `RAPIDAPI_BASE_URL` | `X-RapidAPI-Key` / `Host` | `global` | Marketplace tiered |
| **Arbeitnow** | `ARBEITNOW_ENABLED`, `ARBEITNOW_BASE_URL` | None (free public API) | `de`, `eu`, `gb`, `remote` | Free |
| **Adzuna** | `ADZUNA_ENABLED`, `ADZUNA_APP_ID`, `ADZUNA_APP_KEY`, `ADZUNA_BASE_URL` | `app_id` / `app_key` params | `us`, `gb`, `in`, `ca`, `au`, `de`, `fr`, `nl`, `sg` | Freemium |

**Source Selection Strategy:** `ProviderRegistry.select_providers(country_code)` ranks enabled+configured providers by (1) regional specialization first, then (2) cost/priority tier, capped by `MAX_CONCURRENT_PROVIDERS`. HTTP `400`/`404` errors fail fast so healthy providers return immediately without blocking.

---

## Cross-Provider Deduplication & Analytics Guarantees

1. **Deduplication Precedence:** (1) Exact `source_id` → (2) normalized `(company, title, location)` (corporate suffixes stripped) → (3) SHA-1 description fingerprint. When the same job appears in multiple providers, it counts as **1 unique posting** and retains every source in `source_observations`.
2. **Exact Global Compensation:** Hourly (`× 2080`) and monthly (`× 12`) rates are annualized and converted using reference FX rates. Predicted-only and out-of-range values are excluded. Global percentiles are computed with NumPy over **merged raw observations** — never averaged batch medians.
3. **Single-Count Skill Normalization:** Synonym variants (`Postgres` / `psql` → `PostgreSQL`, `PowerBI` → `Power BI`, `JS` → `JavaScript`, `k8s` → `Kubernetes`) are merged and counted **at most once per unique posting**.
4. **Confidence Thresholds:**
   - **High:** `>= 25` postings and overall quality score `>= 0.72`
   - **Medium:** `>= 10` postings and overall quality score `>= 0.45`
   - **Low:** Thin sample or very low salary disclosure (directional only)
5. **Hiring Outlook (exactly one per brief):** `Favourable`, `Competitive`, or `Hard to fill`, with a one-line justification.

---

## API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/health` | Health probe & non-secret runtime capability summary. |
| `GET` | `/api/providers` | Live health, latency, rate-limit, returned, and unique-contributed metrics for all 8 providers (no secrets). |
| `POST` | `/api/analyses` | Create analysis record and run LangGraph until first HITL pause or completion. |
| `POST` | `/api/analyses/{id}/resume` | Resume paused graph with `Command(resume=...)` (clarification answers or search plan approval/edits). |
| `GET` | `/api/analyses/{id}` | Poll current status, stage, worker statuses, warnings, errors, and pending interrupt payload. |
| `GET` | `/api/analyses/{id}/report` | Return completed Pydantic `MarketBrief` JSON and rendered Markdown report. |
| `GET` | `/api/analyses/{id}/postings` | Paginated cleaned, deduplicated postings supporting the brief. |
| `GET` | `/api/analyses/{id}/events` | Server-Sent Events (SSE) stream of real backend graph execution events. |

---

## Repository Structure

```text
talent-market-scout/
├── backend/
│   ├── app/
│   │   ├── agent/
│   │   │   ├── state.py              # Typed ScoutState + reducers
│   │   │   ├── graph.py              # LangGraph StateGraph wiring & Send fan-out
│   │   │   ├── nodes.py              # Supervisor + 13 specialist worker nodes
│   │   │   └── checkpointer.py       # MemorySaver / PostgresSaver + InMemoryStore
│   │   ├── api/
│   │   │   └── routes.py             # FastAPI REST + SSE endpoints
│   │   ├── core/
│   │   │   ├── config.py             # Centralized Pydantic Settings (backend/.env)
│   │   │   ├── database.py           # SQLAlchemy 2.0 app persistence
│   │   │   ├── events.py             # In-process SSE EventBus
│   │   │   ├── llm.py                # Fast/smart LLM factory + structured fallback
│   │   │   └── logging.py            # Structured logging
│   │   ├── integrations/jobs/
│   │   │   ├── base.py               # Provider ABC, errors, retries, health snapshots
│   │   │   ├── registry.py           # Source Selection Engine & bounded concurrency
│   │   │   └── {indianapi,mantiks,apify,serpapi,coresignal,rapidapi,arbeitnow,adzuna}.py
│   │   ├── schemas/models.py         # All Pydantic data contracts
│   │   ├── services/
│   │   │   ├── data_cleaning.py      # Normalization, cross-provider dedupe, FX
│   │   │   ├── analytics.py          # Deterministic NumPy skills/salary/demand/quality
│   │   │   ├── report_builder.py     # MarketBrief assembly & Markdown renderer
│   │   │   ├── analysis_service.py   # Graph <-> DB lifecycle bridge
│   │   │   └── mock_fixtures.py      # Clearly labeled offline dev/test fixtures
│   │   ├── tools/jobs_tool.py        # LangChain @tool wrapper
│   │   └── main.py                   # FastAPI entrypoint
│   ├── scripts/generate_samples.py   # Generates samples/clear_request & ambiguous_request
│   ├── tests/
│   │   ├── test_scout.py             # 11 graph, analytics, HITL, API tests
│   │   └── test_providers.py         # 12 mocked multi-source provider tests
│   ├── .env.example                  # Complete variable template (no secrets)
│   ├── Dockerfile
│   ├── pyproject.toml                # pytest config
│   └── requirements.txt
├── frontend/
│   ├── app/                          # Next.js App Router (layout, globals, page)
│   ├── components/
│   │   ├── NewAnalysisForm.tsx       # Screen 1: Hiring request form + presets
│   │   ├── ExecutionView.tsx         # Screen 2: Live SSE + HITL clarification & plan editor
│   │   ├── ReportView.tsx            # Screen 3: Recharts report + JSON/MD export
│   │   ├── DataSourcesPanel.tsx      # Collapsible 8-provider health monitor
│   │   ├── WaitingExperience.tsx     # Musical equalizer loader + calm chime toggle
│   │   └── NoticePopup.tsx           # Dismissible partial-failure warning toast
│   ├── hooks/useAnalysisEvents.ts    # SSE EventSource hook
│   ├── services/{api,types}.ts       # Typed REST client
│   └── Dockerfile
├── docs/
│   ├── images/
│   │   ├── system-architecture.jpg
│   │   └── langgraph-workflow.jpg
│   ├── architecture.md               # One-page assessment write-up
│   ├── evaluation.md                 # LLM evaluation methodology & cases
│   └── demo_script.md                # 2–3 minute demo walkthrough script
├── samples/
│   ├── clear_request/                # Data Analyst, Bangalore (report.json/md, run_notes.json)
│   └── ambiguous_request/            # Engineer, Texas (HITL pause/resume sample)
├── docker-compose.yml
├── .gitignore
└── README.md
```

---

## Setup & Running Locally

### 1. Configure Environment (`backend/.env`)
```bash
cp backend/.env.example backend/.env
```
Add your `GEMINI_API_KEY` (or `OPENAI_API_KEY`) and credentials for any job providers you want enabled. For zero-cost offline testing, set `LLM_PROVIDER=mock` and `USE_MOCK_JOBS=true`.

### 2. Start Backend (FastAPI)

**Git Bash / macOS / Linux:**
```bash
cd backend
.venv/Scripts/uvicorn app.main:app --reload --port 8000     # Windows Git Bash
# or: .venv/bin/uvicorn app.main:app --reload --port 8000   # macOS/Linux
```

**Windows PowerShell:**
```powershell
cd backend
.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

### 3. Start Frontend (Next.js)
```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000** (API docs: **http://localhost:8000/docs**, provider health: **http://localhost:8000/api/providers**).

### 4. Docker Compose (PostgreSQL + Backend + Frontend)
```bash
docker compose up --build
```

---

## Testing & Sample Runs

```bash
cd backend
.venv/Scripts/pytest.exe -v           # Runs all 23 tests (0 paid API calls)
.venv/Scripts/python.exe scripts/generate_samples.py
```

Current test suite (**23/23 passing**) covers:
- All 8 provider adapters (success, auth errors, HTTP 429, fast-fail 4xx, timeouts, malformed JSON, pagination, disabled/missing keys).
- Regional source selection, partial failure isolation, and 3-provider cross-deduplication keeping all `source_observations`.
- Clear vs. ambiguous HITL pause/resume, plan editing, bounded 2-retry loop, 230-posting exact global median batch merging, single-count skill synonym merging, missing salary handling, and FastAPI end-to-end tests.

Sample runs included in `samples/`:
- `samples/clear_request/` — `"Data Analyst, Bangalore"` (skips clarification)
- `samples/ambiguous_request/` — `"Engineer, Texas"` (triggers clarification pause, resumes, completes)

> When generated without live Adzuna/provider keys, sample files are explicitly marked `data_source: "mock_fixture"`.

---

## Failure Modes, Trade-Offs & Known Limitations

- **Stale / Deprecated LLM Model IDs:** Google/OpenAI periodically deprecate model aliases; update `FAST_LLM_MODEL` / `ADVANCED_LLM_MODEL` in `backend/.env` without touching code (currently defaults to `gemini-3.8-flash`).
- **Provider-Specific Schema Differences:** Mantiks varies by account tier; Apify and RapidAPI are marketplace/actor platforms whose payload shape depends on the configured `APIFY_ACTOR_ID` / `RAPIDAPI_HOST`.
- **Arbeitnow Filtering:** Because Arbeitnow's public feed has no server-side query/location params, filtering runs client-side over paginated responses.
- **Static FX Rates:** Cross-currency salary normalization uses documented reference rates rather than a live FX feed.
- **In-Memory Checkpointer Default:** Restarting FastAPI resets `MemorySaver` active paused threads (completed reports remain persisted in SQLAlchemy DB). Switch `CHECKPOINTER_BACKEND=postgres` in production after installing `langgraph-checkpoint-postgres`.
- **Single-Process SSE Bus:** For multi-replica horizontal scaling, replace `core/events.py` with Redis Pub/Sub.

---

## Security Notes

- **Never commit** `backend/.env`, API keys, tokens, or confidential assessment PDFs (enforced by `.gitignore`).
- **Never place** private API keys inside `frontend/.env.local` — the browser only sees `NEXT_PUBLIC_API_URL`.
- `/health` and `/api/providers` expose only boolean/metric telemetry and never return secret values.
- If a credential is ever accidentally committed, rotate it immediately at the provider dashboard.
