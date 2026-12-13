"""Generate the two required sample runs in ../samples/.

Sample 1: Clear request ("Data Analyst, Bangalore") -> skips clarification.
Sample 2: Ambiguous request ("Engineer, Texas") -> triggers clarification pause & resumes.

Uses real Adzuna API when credentials exist; otherwise uses clearly labeled
mock fixtures (`USE_MOCK_JOBS=true`).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))

from app.core.config import get_settings

# Enable mock fixtures only if real Adzuna keys aren't configured
settings = get_settings()
if not settings.has_adzuna_credentials:
    os.environ["USE_MOCK_JOBS"] = "true"
    get_settings.cache_clear()

from langgraph.types import Command

from app.agent.checkpointer import reset_checkpointer
from app.agent.graph import build_scout_graph
from app.schemas.models import HiringRequest


def _write_sample(folder: Path, brief, markdown: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "report.json").write_text(
        json.dumps(brief.model_dump(), indent=2), encoding="utf-8"
    )
    (folder / "report.md").write_text(markdown, encoding="utf-8")
    (folder / "run_notes.json").write_text(
        json.dumps(brief.run_notes.model_dump(), indent=2), encoding="utf-8"
    )


def run_clear_sample() -> None:
    reset_checkpointer()
    graph = build_scout_graph()
    config = {"configurable": {"thread_id": "sample-clear-bangalore"}}
    req = HiringRequest(role="Data Analyst", location="Bangalore", currency="INR")
    graph.invoke(
        {"analysis_id": "sample-clear", "thread_id": "sample-clear-bangalore", "request": req, "worker_statuses": {}, "errors": [], "warnings": []},
        config=config,
    )
    # Approve drafted search plan (clarification was skipped)
    out = graph.invoke(
        Command(resume={"type": "search_plan_approval", "approved": True}),
        config=config,
    )
    _write_sample(REPO / "samples" / "clear_request", out["final_brief"], out["markdown_report"])
    print("Generated samples/clear_request/")


def run_ambiguous_sample() -> None:
    reset_checkpointer()
    graph = build_scout_graph()
    config = {"configurable": {"thread_id": "sample-ambiguous-texas"}}
    req = HiringRequest(role="Engineer", location="Texas", currency="USD")
    graph.invoke(
        {"analysis_id": "sample-ambiguous", "thread_id": "sample-ambiguous-texas", "request": req, "worker_statuses": {}, "errors": [], "warnings": []},
        config=config,
    )
    # Step 2: resume clarification pause
    graph.invoke(
        Command(
            resume={
                "type": "clarification",
                "answers": {
                    "role_specialization": "Software Engineer",
                    "location_scope": "Austin, TX",
                    "seniority": "Senior",
                },
            }
        ),
        config=config,
    )
    # Approve search plan
    out = graph.invoke(
        Command(resume={"type": "search_plan_approval", "approved": True}),
        config=config,
    )
    _write_sample(REPO / "samples" / "ambiguous_request", out["final_brief"], out["markdown_report"])
    print("Generated samples/ambiguous_request/")


if __name__ == "__main__":
    run_clear_sample()
    run_ambiguous_sample()
