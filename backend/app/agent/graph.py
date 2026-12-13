"""Parent LangGraph StateGraph wiring the Supervisor, HITL pauses, retries, and `Send` fan-out."""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from app.agent.checkpointer import get_checkpointer, get_preference_store
from app.agent.nodes import (
    aggregate_results_node,
    analyze_batch_worker,
    approve_search_plan_node,
    broaden_search_node,
    clarify_node,
    data_cleaning_node,
    intake_node,
    job_retrieval_node,
    prepare_batches_node,
    report_generation_node,
    search_planner_node,
    supervisor_validation_node,
    validate_request_node,
)
from app.agent.state import ScoutState
from app.core.config import get_settings


def route_after_validation(state: ScoutState) -> Literal["clarify", "search_planner"]:
    """Explicit conditional edge 1: clarify ambiguous requests or proceed directly."""
    if state.get("is_request_clear", False):
        return "search_planner"
    return "clarify"


def route_after_cleaning(state: ScoutState) -> Literal["broaden_search", "prepare_batches"]:
    """Explicit conditional edge 2: broaden search (max 2 retries) or move to analysis."""
    settings = get_settings()
    total = state.get("total_postings", 0)
    attempt = state.get("search_attempt", 1)
    max_total_attempts = 1 + settings.max_search_retries

    # Skip retries if API credentials are missing (cannot fetch more)
    if state.get("errors"):
        return "prepare_batches"

    if total < settings.min_postings_threshold and attempt < max_total_attempts:
        return "broaden_search"
    return "prepare_batches"


def dispatch_parallel_batches(state: ScoutState) -> list[Send]:
    """Fan out posting batches in parallel using LangGraph's `Send` API."""
    batches = state.get("analysis_batches") or [[]]
    req = state["request"]
    return [
        Send(
            "analyze_batch_worker",
            {
                "batch_index": idx,
                "batch_postings": batch,
                "target_currency": req.currency,
                "required_skills": req.required_skills,
            },
        )
        for idx, batch in enumerate(batches)
    ]


def build_scout_graph(checkpointer=None, store=None):
    """Compile and return the Talent Market Scout LangGraph StateGraph."""
    builder = StateGraph(ScoutState)

    # Register nodes
    builder.add_node("intake", intake_node)
    builder.add_node("validate_request", validate_request_node)
    builder.add_node("clarify", clarify_node)
    builder.add_node("search_planner", search_planner_node)
    builder.add_node("approve_search_plan", approve_search_plan_node)
    builder.add_node("job_retrieval", job_retrieval_node)
    builder.add_node("data_cleaning", data_cleaning_node)
    builder.add_node("broaden_search", broaden_search_node)
    builder.add_node("prepare_batches", prepare_batches_node)
    builder.add_node("analyze_batch_worker", analyze_batch_worker)
    builder.add_node("aggregate_results", aggregate_results_node)
    builder.add_node("supervisor_validation", supervisor_validation_node)
    builder.add_node("report_generation", report_generation_node)

    # Flow wiring
    builder.add_edge(START, "intake")
    builder.add_edge("intake", "validate_request")

    # Conditional Edge 1: Is clarification required?
    builder.add_conditional_edges(
        "validate_request",
        route_after_validation,
        {
            "clarify": "clarify",
            "search_planner": "search_planner",
        },
    )
    builder.add_edge("clarify", "search_planner")

    # Second HITL pause: Search plan approval / edit
    builder.add_edge("search_planner", "approve_search_plan")
    builder.add_edge("approve_search_plan", "job_retrieval")
    builder.add_edge("job_retrieval", "data_cleaning")

    # Conditional Edge 2: Enough postings? (max 2 broaden retries)
    builder.add_conditional_edges(
        "data_cleaning",
        route_after_cleaning,
        {
            "broaden_search": "broaden_search",
            "prepare_batches": "prepare_batches",
        },
    )
    builder.add_edge("broaden_search", "job_retrieval")

    # Parallel Send fan-out -> reducer aggregation
    builder.add_conditional_edges(
        "prepare_batches",
        dispatch_parallel_batches,
        ["analyze_batch_worker"],
    )
    builder.add_edge("analyze_batch_worker", "aggregate_results")

    # Final validation & brief generation
    builder.add_edge("aggregate_results", "supervisor_validation")
    builder.add_edge("supervisor_validation", "report_generation")
    builder.add_edge("report_generation", END)

    return builder.compile(
        checkpointer=checkpointer if checkpointer is not None else get_checkpointer(),
        store=store if store is not None else get_preference_store(),
    )


_compiled_graph = None


def get_scout_graph():
    """Return cached compiled graph singleton."""
    global _compiled_graph
    if _compiled_graph is None:
        _compiled_graph = build_scout_graph()
    return _compiled_graph
