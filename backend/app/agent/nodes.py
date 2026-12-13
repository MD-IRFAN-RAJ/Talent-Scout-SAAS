"""Supervisor and specialist worker nodes for Talent Market Scout."""

from __future__ import annotations

import json
import re
from typing import Any

from langgraph.types import interrupt

from app.agent.checkpointer import get_preference_store
from app.agent.state import BatchWorkerState, ScoutState
from app.core.config import get_settings
from app.core.events import event_bus
from app.core.llm import get_chat_model, invoke_structured_with_fallback
from app.core.logging import get_logger
from app.schemas.models import (
    ClarificationCheck,
    ClarificationQuestion,
    HiringRequest,
    JobPosting,
    SearchPlan,
)
from app.services.adzuna_client import CURRENCY_BY_COUNTRY, infer_country_code
from app.services.analytics import analyze_batch, merge_batch_results
from app.services.data_cleaning import clean_and_dedupe_postings
from app.services.report_builder import build_market_brief, render_markdown_report
from app.tools.jobs_tool import execute_jobs_tool, search_adzuna_jobs

logger = get_logger(__name__)

# Ambiguity heuristics used deterministically alongside LLM check
_BROAD_ROLES = {
    "engineer",
    "developer",
    "analyst",
    "manager",
    "designer",
    "consultant",
    "specialist",
    "architect",
    "associate",
    "intern",
    "scientist",
    "coordinator",
    "lead",
    "director",
}

_BROAD_LOCATIONS = {
    "texas",
    "california",
    "new york",
    "florida",
    "illinois",
    "india",
    "usa",
    "us",
    "united states",
    "uk",
    "united kingdom",
    "canada",
    "germany",
    "australia",
    "europe",
    "asia",
    "tx",
    "ca",
    "fl",
}


def _emit(state: ScoutState, event_type: str, message: str, extra: dict[str, Any] | None = None) -> None:
    analysis_id = state.get("analysis_id", "")
    if not analysis_id:
        return
    payload: dict[str, Any] = {
        "stage": state.get("current_stage", event_type),
        "message": message,
    }
    if extra:
        payload.update(extra)
    event_bus.publish(analysis_id, event_type, payload)


def _deterministic_clarity_check(request: HiringRequest) -> ClarificationCheck:
    """Fast, reliable ambiguity detector requiring zero external API calls."""
    role_clean = re.sub(r"\s+", " ", request.role.strip().lower())
    loc_clean = re.sub(r"\s+", " ", request.location.strip().lower())
    role_words = role_clean.split()

    questions: list[ClarificationQuestion] = []

    if role_clean in _BROAD_ROLES or (len(role_words) == 1 and len(role_clean) <= 12):
        if "engineer" in role_clean:
            opts = ["Software Engineer", "Mechanical Engineer", "Civil Engineer", "Data Engineer"]
        elif "analyst" in role_clean:
            opts = ["Data Analyst", "Business Analyst", "Financial Analyst", "Product Analyst"]
        elif "developer" in role_clean:
            opts = ["Backend Developer", "Frontend Developer", "Full Stack Developer", "Mobile Developer"]
        elif "manager" in role_clean:
            opts = ["Product Manager", "Engineering Manager", "Project Manager", "Account Manager"]
        else:
            opts = []
        questions.append(
            ClarificationQuestion(
                id="role_specialization",
                question=f'What specific specialization of "{request.role}" are you hiring for?',
                reason="A broad single-word title mixes unrelated labor markets and salary bands.",
                options=opts,
            )
        )

    if loc_clean in _BROAD_LOCATIONS and request.work_mode != "remote":
        if loc_clean in ("texas", "tx"):
            opts = ["Austin, TX", "Dallas, TX", "Houston, TX", "Whole state of Texas"]
        elif loc_clean in ("california", "ca"):
            opts = ["San Francisco, CA", "Los Angeles, CA", "San Diego, CA", "Whole state of California"]
        elif loc_clean == "india":
            opts = ["Bangalore", "Hyderabad", "Mumbai", "Remote across India"]
        else:
            opts = [f"Major metro in {request.location}", f"Anywhere in {request.location}"]
        questions.append(
            ClarificationQuestion(
                id="location_scope",
                question=f'For "{request.location}", should we target a specific city or the entire region?',
                reason="Salaries and employer density vary substantially across metros within a state or country.",
                options=opts,
            )
        )

    if questions and request.seniority == "unspecified" and len(questions) < 3:
        questions.append(
            ClarificationQuestion(
                id="seniority",
                question="What seniority level are you targeting (e.g., junior, mid, senior)?",
                reason="Compensation bands differ sharply between entry-level and senior roles.",
                options=["Junior", "Mid-level", "Senior", "Lead / Staff"],
            )
        )

    if questions:
        return ClarificationCheck(
            is_clear=False,
            reasoning=f"Request needs clarification on {', '.join(q.id for q in questions)}.",
            questions=questions[:3],
        )

    return ClarificationCheck(
        is_clear=True,
        reasoning=f'Role "{request.role}" and location "{request.location}" are sufficiently specific.',
        questions=[],
    )


def intake_node(state: ScoutState) -> dict[str, Any]:
    """Step 1: Normalize HiringRequest and enrich defaults from LangGraph Store."""
    req = state["request"]
    if isinstance(req, dict):
        req = HiringRequest.model_validate(req)

    # Stretch goal: remember user preferred currency across runs via LangGraph Store
    store = get_preference_store()
    namespace = ("user_preferences", req.user_id)
    saved_pref = store.get(namespace, "currency")
    inferred_cc = infer_country_code(req.location, get_settings().adzuna_default_country)
    if req.currency == "USD" and saved_pref and isinstance(saved_pref.value, dict):
        pref_curr = saved_pref.value.get("currency")
        if pref_curr and inferred_cc != "us":
            req = req.model_copy(update={"currency": pref_curr})
    elif req.currency:
        store.put(namespace, "currency", {"currency": req.currency.upper()})

    # If user picked a non-US city and left default USD, infer local currency transparently
    if req.currency == "USD" and inferred_cc != "us" and inferred_cc in CURRENCY_BY_COUNTRY:
        req = req.model_copy(update={"currency": CURRENCY_BY_COUNTRY[inferred_cc]})

    _emit(
        {**state, "current_stage": "intake"},
        "stage_update",
        f"Received hiring request: {req.role} in {req.location} ({req.currency})",
        {"worker": "intake", "status": "completed"},
    )
    return {
        "request": req,
        "search_attempt": state.get("search_attempt", 0),
        "raw_postings": state.get("raw_postings", []),
        "current_stage": "intake",
        "worker_statuses": {"intake": "completed"},
    }


def validate_request_node(state: ScoutState) -> dict[str, Any]:
    """Assess whether the HiringRequest is clear enough to plan a search."""
    req = state["request"]

    # Always run deterministic guardrail first; optionally refine with fast LLM
    det_check = _deterministic_clarity_check(req)
    check = det_check

    if det_check.is_clear:
        # Ask fast LLM only when rule check says clear, in case of subtle domain ambiguity
        llm_check = invoke_structured_with_fallback(
            schema=ClarificationCheck,
            system_prompt=(
                "Decide if this hiring request is specific enough to query a jobs API directly. "
                "Mark is_clear=False ONLY if the role is genuinely vague (e.g., 'Engineer', 'Manager') "
                "or the location is too broad to give useful salary/demand data (e.g., 'Texas', 'India'). "
                "For clear requests like 'Data Analyst, Bangalore' or 'Senior Backend Engineer, Austin TX', "
                "return is_clear=True with an empty questions list."
            ),
            user_prompt=req.model_dump_json(),
            tier="fast",
            fallback_tier=None,
        )
        if llm_check is not None:
            check = llm_check

    msg = (
        "Request is clear — skipping clarification pause."
        if check.is_clear
        else f"Ambiguous request detected ({len(check.questions)} clarifying question(s))."
    )
    _emit(
        {**state, "current_stage": "validate_request"},
        "stage_update",
        msg,
        {"worker": "clarification", "status": "completed" if check.is_clear else "waiting_human"},
    )

    return {
        "is_request_clear": check.is_clear,
        "clarification_reason": check.reasoning,
        "clarification_questions": check.questions,
        "current_stage": "validate_request",
        "supervisor_decision": "plan_search" if check.is_clear else "clarify",
        "worker_statuses": {"clarification": "completed" if check.is_clear else "waiting_human"},
    }


def clarify_node(state: ScoutState) -> dict[str, Any]:
    """Step 2 HITL Pause: Suspend graph via `interrupt()` and resume with user answers."""
    questions = state.get("clarification_questions", [])
    req = state["request"]

    _emit(
        {**state, "current_stage": "clarification_pause"},
        "interrupt",
        "Waiting for user clarification answers.",
        {
            "interrupt_type": "clarification",
            "questions": [q.model_dump() for q in questions],
        },
    )

    # LangGraph pauses execution here and persists state via checkpointer
    resume_payload = interrupt(
        {
            "type": "clarification",
            "reason": state.get("clarification_reason", ""),
            "questions": [q.model_dump() for q in questions],
        }
    )

    answers: dict[str, str] = {}
    if isinstance(resume_payload, dict):
        raw_ans = resume_payload.get("answers", resume_payload)
        if isinstance(raw_ans, dict):
            answers = {str(k): str(v).strip() for k, v in raw_ans.items() if str(v).strip()}
    elif isinstance(resume_payload, str) and resume_payload.strip():
        if questions:
            answers[questions[0].id] = resume_payload.strip()

    # Apply clarification answers to HiringRequest cleanly
    updated_role = req.role
    updated_location = req.location
    updated_seniority = req.seniority

    for key, val in answers.items():
        if not val or val.lower() in ("any", "not sure", "skip", "either"):
            continue
        k_low = key.lower()
        if "role" in k_low or "special" in k_low:
            updated_role = val
        elif "loc" in k_low or "city" in k_low:
            updated_location = val
        elif "senior" in k_low:
            v_low = val.lower()
            for level in ("intern", "junior", "mid", "senior", "lead", "executive"):
                if level in v_low:
                    updated_seniority = level  # type: ignore[assignment]
                    break

    updated_req = req.model_copy(
        update={
            "role": updated_role,
            "location": updated_location,
            "seniority": updated_seniority,
        }
    )

    _emit(
        {**state, "current_stage": "clarification_resumed"},
        "stage_update",
        f"Clarification received. Updated target: {updated_req.role} in {updated_req.location}.",
        {"worker": "clarification", "status": "completed"},
    )

    return {
        "request": updated_req,
        "clarification_answers": answers,
        "is_request_clear": True,
        "current_stage": "clarification_resumed",
        "worker_statuses": {"clarification": "completed"},
    }


def _build_default_search_plan(req: HiringRequest) -> SearchPlan:
    settings = get_settings()
    base_role = req.role.strip()
    cc = infer_country_code(req.location, settings.adzuna_default_country)

    variants = [base_role]
    if req.seniority not in ("unspecified",) and req.seniority.lower() not in base_role.lower():
        variants.append(f"{req.seniority.title()} {base_role}")

    low = base_role.lower()
    if "data analyst" in low:
        variants += ["Analytics Specialist", "BI Analyst"]
    elif "software engineer" in low:
        variants += ["Software Developer", "Backend Engineer"]
    elif "product manager" in low:
        variants += ["Product Owner", "Technical Product Manager"]
    elif "machine learning" in low or "ml engineer" in low:
        variants += ["AI Engineer", "Data Scientist"]
    else:
        variants += [f"{base_role} Specialist"]

    # Dedupe preserving order
    deduped = list(dict.fromkeys(v.strip() for v in variants if v.strip()))[:4]

    return SearchPlan(
        title_variants=deduped,
        keywords=list(req.required_skills)[:6],
        location=req.location,
        country_code=cc,
        date_range_days=30,
        target_postings=settings.target_postings,
        rationale=(
            f"Searching {len(deduped)} title variants across {req.location} (country={cc.upper()}) "
            "over the last 30 days to gather a representative unique sample."
        ),
        broadened=False,
    )


def search_planner_node(state: ScoutState) -> dict[str, Any]:
    """Draft an editable SearchPlan using the capable LLM with deterministic fallback."""
    req = state["request"]
    fallback_plan = _build_default_search_plan(req)

    llm_plan = invoke_structured_with_fallback(
        schema=SearchPlan,
        system_prompt=(
            "Create a focused job-market SearchPlan for the Adzuna Jobs API. "
            "Include 2-4 realistic job title variations, relevant keywords, the target location, "
            "2-letter Adzuna country code (us, in, gb, ca, au, de, fr, nl, sg), date_range_days (usually 30), "
            "and target_postings (50-150)."
        ),
        user_prompt=req.model_dump_json(),
        tier="smart",
        fallback_tier="fast",
    )

    plan = llm_plan or fallback_plan
    if not plan.title_variants:
        plan = fallback_plan

    _emit(
        {**state, "current_stage": "search_planner"},
        "stage_update",
        f"Drafted search plan with {len(plan.title_variants)} title variants for {plan.location}.",
        {"worker": "search_planner", "status": "completed", "search_plan": plan.model_dump()},
    )

    return {
        "search_plan": plan,
        "current_stage": "search_planner",
        "worker_statuses": {"search_planner": "completed"},
    }


def approve_search_plan_node(state: ScoutState) -> dict[str, Any]:
    """Second HITL Pause: Let user approve or edit the drafted SearchPlan before fetching."""
    plan = state["search_plan"]

    _emit(
        {**state, "current_stage": "search_plan_approval"},
        "interrupt",
        "Waiting for user approval of the search plan.",
        {
            "interrupt_type": "search_plan_approval",
            "search_plan": plan.model_dump(),
        },
    )

    resume_payload = interrupt(
        {
            "type": "search_plan_approval",
            "search_plan": plan.model_dump(),
        }
    )

    final_plan = plan
    if isinstance(resume_payload, dict):
        edited = resume_payload.get("search_plan")
        if isinstance(edited, dict):
            try:
                final_plan = SearchPlan.model_validate(edited)
            except Exception as exc:
                logger.warning("Invalid edited search plan ignored: %s", exc)

    _emit(
        {**state, "current_stage": "search_plan_approved"},
        "stage_update",
        f"Search plan approved ({', '.join(final_plan.title_variants)}).",
        {"worker": "search_planner", "status": "completed"},
    )

    return {
        "search_plan": final_plan,
        "search_plan_approved": True,
        "current_stage": "search_plan_approved",
        "worker_statuses": {"search_planner": "completed"},
    }


def job_retrieval_node(state: ScoutState) -> dict[str, Any]:
    """Retrieve postings via the LangChain `@tool`, preferring LLM tool calling."""
    settings = get_settings()
    plan = state["search_plan"]
    attempt = state.get("search_attempt", 0) + 1
    existing_raw = list(state.get("raw_postings", []))
    errors: list[str] = []
    warnings: list[str] = []
    data_source = "adzuna"

    new_rows: list[dict[str, Any]] = []
    tool_calls_executed = 0

    # Bind the LangChain @tool to the fast model when credentials exist
    model = get_chat_model(tier="fast", settings=settings)
    if model is not None:
        try:
            model_with_tools = model.bind_tools([search_adzuna_jobs])
            ai_msg = model_with_tools.invoke(
                [
                    (
                        "system",
                        "You are a job retrieval agent. Call `search_adzuna_jobs` for each title variant "
                        "in the approved search plan. Stay within the specified location and date range.",
                    ),
                    (
                        "human",
                        f"Fetch postings using this plan:\n{plan.model_dump_json()}",
                    ),
                ]
            )
            for tc in getattr(ai_msg, "tool_calls", []) or []:
                if tc.get("name") == "search_adzuna_jobs":
                    args = tc.get("args", {})
                    raw_str = search_adzuna_jobs.invoke(args)
                    payload = json.loads(raw_str)
                    tool_calls_executed += 1
                    if payload.get("error"):
                        warnings.append(f"Tool error for {args.get('job_title')}: {payload['error']}")
                    if payload.get("source") == "mock_fixture":
                        data_source = "mock_fixture"
                    new_rows.extend(payload.get("results", []))
        except Exception as exc:
            logger.warning("LLM tool-calling retrieval fell back to direct tool execution: %s", exc)

    # Guarantee coverage of planned title variants (or run directly when offline)
    if tool_calls_executed == 0:
        sources_seen: set[str] = set()
        for variant in plan.title_variants:
            payload = execute_jobs_tool(
                job_title=variant,
                location=plan.location,
                country_code=plan.country_code,
                max_days_old=plan.date_range_days,
                results_per_page=min(50, max(20, plan.target_postings // max(1, len(plan.title_variants)))),
                page=attempt,
            )
            if payload.get("error"):
                warnings.append(f"Retrieval warning ({variant}): {payload['error']}")
            src = str(payload.get("source") or "")
            if src == "mock_fixture":
                data_source = "mock_fixture"
                sources_seen.add("mock_fixture")
            elif src and src != "error":
                for s in src.split(","):
                    if s.strip():
                        sources_seen.add(s.strip())
            elif src == "error" and not settings.has_adzuna_credentials and not payload.get("providers_used"):
                errors.append(
                    "No job-data providers returned results. Configure provider credentials in backend/.env "
                    "or enable USE_MOCK_JOBS=true for offline development."
                )
                break
            new_rows.extend(payload.get("results", []))
        if sources_seen and data_source != "mock_fixture":
            data_source = ",".join(sorted(sources_seen))

    combined_raw = existing_raw + new_rows
    if data_source == "mock_fixture":
        warnings.append("Using deterministic local mock fixtures (not live Adzuna postings).")

    _emit(
        {**state, "current_stage": "job_retrieval"},
        "stage_update",
        f"Attempt {attempt}: fetched {len(new_rows)} raw postings (cumulative: {len(combined_raw)}).",
        {
            "worker": "retrieval",
            "status": "completed",
            "raw_fetched": len(combined_raw),
            "search_attempt": attempt,
            "data_source": data_source,
        },
    )

    return {
        "raw_postings": combined_raw,
        "search_attempt": attempt,
        "data_source": data_source,
        "errors": errors,
        "warnings": warnings,
        "current_stage": "job_retrieval",
        "worker_statuses": {"retrieval": "completed"},
    }


def data_cleaning_node(state: ScoutState) -> dict[str, Any]:
    """Normalize, deduplicate, and relevance-filter raw job postings."""
    from collections import Counter
    from app.integrations.jobs.registry import get_provider_registry

    req = state["request"]
    raw_postings = state.get("raw_postings", [])
    cleaned, dupes, irrelevant = clean_and_dedupe_postings(raw_postings, req)

    # Record unique contribution counts per provider in health monitoring
    contrib = Counter(p.source for p in cleaned if p.source != "mock_fixture")
    if contrib:
        get_provider_registry().record_unique_contributions(dict(contrib))

    warnings: list[str] = []
    if dupes > 0:
        logger.info("Removed %d duplicate posting(s).", dupes)
    if irrelevant > 0:
        warnings.append(f"Filtered out {irrelevant} low-relevance posting(s).")

    _emit(
        {**state, "current_stage": "data_cleaning"},
        "stage_update",
        f"Cleaned {len(cleaned)} unique relevant postings ({dupes} duplicates removed, {irrelevant} filtered).",
        {
            "worker": "data_cleaning",
            "status": "completed",
            "total_postings": len(cleaned),
            "duplicates_removed": dupes,
        },
    )

    return {
        "normalized_postings": cleaned,
        "total_postings": len(cleaned),
        "duplicates_removed": dupes,
        "irrelevant_filtered": irrelevant,
        "warnings": warnings,
        "current_stage": "data_cleaning",
        "worker_statuses": {"data_cleaning": "completed"},
    }


def broaden_search_node(state: ScoutState) -> dict[str, Any]:
    """Widen search parameters when fewer than MIN_POSTINGS_THRESHOLD were found (max 2 retries)."""
    plan = state["search_plan"]
    req = state["request"]
    attempt = state.get("search_attempt", 1)

    new_days = min(120, plan.date_range_days + 30)
    new_variants = list(plan.title_variants)
    # Strip seniority adjectives on broaden to increase recall
    base_role = re.sub(r"\b(senior|junior|lead|principal|staff|associate|intern)\b", "", req.role, flags=re.I)
    base_role = re.sub(r"\s+", " ", base_role).strip()
    if base_role and base_role not in new_variants:
        new_variants.append(base_role)

    new_location = plan.location
    if attempt >= 2 and "," in plan.location:
        # On the second retry, widen from city to parent region/state
        new_location = plan.location.split(",", 1)[1].strip()

    broadened = plan.model_copy(
        update={
            "title_variants": new_variants[:6],
            "date_range_days": new_days,
            "location": new_location,
            "broadened": True,
            "rationale": f"Broadened search on retry #{attempt} (date_range={new_days}d, location={new_location}).",
        }
    )

    msg = f"Too few postings ({state.get('total_postings', 0)}); broadening search (retry {attempt}/2)."
    _emit(
        {**state, "current_stage": "broaden_search"},
        "stage_update",
        msg,
        {"worker": "retrieval", "status": "retrying"},
    )

    return {
        "search_plan": broadened,
        "warnings": [msg],
        "current_stage": "broaden_search",
        "worker_statuses": {"retrieval": "retrying"},
    }


def prepare_batches_node(state: ScoutState) -> dict[str, Any]:
    """Partition postings into ~50-posting batches when volume exceeds 200."""
    settings = get_settings()
    postings: list[JobPosting] = state.get("normalized_postings", [])
    threshold = settings.parallel_batch_threshold
    batch_size = settings.batch_size

    if len(postings) > threshold:
        batches = [postings[i : i + batch_size] for i in range(0, len(postings), batch_size)]
    else:
        batches = [postings]

    mode_label = f"parallel ({len(batches)} batches via Send)" if len(batches) > 1 else "single batch"
    _emit(
        {**state, "current_stage": "parallel_analysis"},
        "stage_update",
        f"Prepared {len(postings)} postings for {mode_label} analysis.",
        {
            "worker": "analytics",
            "status": "running",
            "batch_count": len(batches),
            "parallel_mode": len(batches) > 1,
        },
    )

    return {
        "analysis_batches": batches,
        "current_stage": "parallel_analysis",
        "worker_statuses": {
            "skills": "running",
            "salary": "running",
            "demand": "running",
            "quality": "running",
        },
    }


def analyze_batch_worker(worker_state: BatchWorkerState) -> dict[str, Any]:
    """Worker invoked via LangGraph `Send` API for each posting batch."""
    batch_idx = worker_state["batch_index"]
    postings = worker_state["batch_postings"]
    required_skills = worker_state.get("required_skills", [])

    result = analyze_batch(
        batch_index=batch_idx,
        postings=postings,
        required_skills=required_skills,
    )
    return {"batch_results": [result]}


def aggregate_results_node(state: ScoutState) -> dict[str, Any]:
    """Merge all batch outputs globally (exact median/IQR across raw salary observations)."""
    req = state["request"]
    batch_results = state.get("batch_results", [])
    raw_fetched = len(state.get("raw_postings", []))
    dupes = state.get("duplicates_removed", 0)
    irrelevant = state.get("irrelevant_filtered", 0)

    skills, salary, demand, quality = merge_batch_results(
        batch_results=batch_results,
        currency=req.currency,
        raw_postings_fetched=raw_fetched,
        duplicates_removed=dupes,
        irrelevant_filtered=irrelevant,
    )

    _emit(
        {**state, "current_stage": "result_aggregation"},
        "stage_update",
        f"Aggregated {len(batch_results)} batch(es): confidence={quality.overall_confidence}, "
        f"skills={skills.unique_skills_found}, salary_disclosure={salary.disclosure_percentage:.1f}%.",
        {
            "worker": "aggregation",
            "status": "completed",
            "confidence": quality.overall_confidence,
        },
    )

    return {
        "skills_analysis": skills,
        "salary_analysis": salary,
        "demand_analysis": demand,
        "quality_analysis": quality,
        "confidence": quality.overall_confidence,
        "current_stage": "result_aggregation",
        "worker_statuses": {
            "skills": "completed",
            "salary": "completed",
            "demand": "completed",
            "quality": "completed",
        },
    }


def supervisor_validation_node(state: ScoutState) -> dict[str, Any]:
    """Verify output completeness before triggering final report generation."""
    warnings: list[str] = []
    if state.get("total_postings", 0) == 0:
        warnings.append("Zero relevant postings passed cleaning; brief will state data insufficiency explicitly.")
    if state.get("search_attempt", 1) >= 3 and state.get("total_postings", 0) < get_settings().min_postings_threshold:
        warnings.append("Reached maximum search expansion retries (2) with limited sample size.")

    _emit(
        {**state, "current_stage": "supervisor_validation"},
        "stage_update",
        "Supervisor validated worker outputs; proceeding to report generation.",
        {"worker": "supervisor", "status": "completed"},
    )
    return {
        "warnings": warnings,
        "current_stage": "supervisor_validation",
        "supervisor_decision": "generate_report",
        "worker_statuses": {"supervisor": "completed"},
    }


def report_generation_node(state: ScoutState) -> dict[str, Any]:
    """Build final structured Pydantic MarketBrief and Markdown rendering."""
    settings = get_settings()
    req = state["request"]
    postings = state.get("normalized_postings", [])
    batches = state.get("analysis_batches", [[]])

    brief = build_market_brief(
        analysis_id=state.get("analysis_id", "local-run"),
        request=req,
        postings=postings,
        demand=state["demand_analysis"],
        salary=state["salary_analysis"],
        skills=state["skills_analysis"],
        quality=state["quality_analysis"],
        clarification_questions=state.get("clarification_questions", []),
        clarification_answers=state.get("clarification_answers", {}),
        search_attempts=state.get("search_attempt", 1),
        batches_processed=len(batches),
        parallel_mode=len(batches) > 1,
        data_source=state.get("data_source", "adzuna"),
        llm_provider=settings.llm_provider if settings.has_llm_credentials else "deterministic-fallback",
        warnings=state.get("warnings", []),
        errors=state.get("errors", []),
    )
    markdown = render_markdown_report(brief)

    _emit(
        {**state, "current_stage": "completed"},
        "completed",
        f"Market brief completed for {brief.role} in {brief.location} ({brief.hiring_outlook}).",
        {
            "worker": "report",
            "status": "completed",
            "hiring_outlook": brief.hiring_outlook,
            "confidence": brief.overall_confidence,
        },
    )

    return {
        "final_brief": brief,
        "markdown_report": markdown,
        "current_stage": "completed",
        "worker_statuses": {"report": "completed"},
    }
