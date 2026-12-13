"""Comprehensive automated test suite for Talent Market Scout (zero paid API calls)."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import httpx
import numpy as np
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore
from langgraph.types import Command

# Force deterministic offline config before importing app modules
os.environ["LLM_PROVIDER"] = "mock"
os.environ["USE_MOCK_JOBS"] = "true"
os.environ["DATABASE_URL"] = "sqlite:///:memory:"

from app.agent.checkpointer import reset_checkpointer
from app.agent.graph import build_scout_graph
from app.core.config import Settings, get_settings
from app.core.database import Base, get_db, init_db
from app.main import create_app
from app.schemas.models import HiringRequest, MarketBrief, SearchPlan
from app.services.adzuna_client import AdzunaClient, AdzunaClientError
from app.services.analytics import analyze_batch, extract_skills_from_text, merge_batch_results
from app.services.data_cleaning import (
    annualize_salary,
    clean_and_dedupe_postings,
    convert_currency,
    detect_salary_period,
)
from app.services.mock_fixtures import generate_mock_postings


@pytest.fixture(autouse=True)
def _reset_caches():
    get_settings.cache_clear()
    reset_checkpointer()
    yield
    get_settings.cache_clear()
    reset_checkpointer()


# --- 1. Data Cleaning & Deduplication ---


def test_deduplication_by_source_meta_and_fingerprint():
    req = HiringRequest(role="Data Analyst", location="Bangalore", currency="INR")
    raw = [
        {
            "id": "101",
            "title": "Data Analyst",
            "company": {"display_name": "Acme Corp."},
            "location": {"display_name": "Bangalore"},
            "description": "We need SQL, Python, and Tableau experience to build executive dashboards daily.",
            "redirect_url": "https://example.com/101",
            "salary_min": 900000,
            "salary_max": 1200000,
            "_source": "adzuna",
            "_currency": "INR",
        },
        # Duplicate by exact source_id
        {
            "id": "101",
            "title": "Data Analyst",
            "company": {"display_name": "Acme Corp."},
            "location": {"display_name": "Bangalore"},
            "description": "Different text",
            "_source": "adzuna",
            "_currency": "INR",
        },
        # Duplicate by normalized company + title + location ("Corp" stripped)
        {
            "id": "102",
            "title": "data analyst",
            "company": {"display_name": "Acme"},
            "location": {"display_name": "bangalore"},
            "description": "Another wording entirely for the same role.",
            "_source": "adzuna",
            "_currency": "INR",
        },
        # Duplicate by description fingerprint
        {
            "id": "103",
            "title": "Senior Data Analyst",
            "company": {"display_name": "Subsidiary LLC"},
            "location": {"display_name": "Bangalore"},
            "description": "We need SQL, Python, and Tableau experience to build executive dashboards daily.",
            "_source": "adzuna",
            "_currency": "INR",
        },
        # Irrelevant role filtered out
        {
            "id": "104",
            "title": "Executive Pastry Chef",
            "company": {"display_name": "Bakery Co"},
            "location": {"display_name": "Bangalore"},
            "description": "Bake croissants and manage kitchen inventory.",
            "_source": "adzuna",
            "_currency": "INR",
        },
    ]

    cleaned, dupes, filtered = clean_and_dedupe_postings(raw, req)
    assert len(cleaned) == 1
    assert dupes == 3
    assert filtered == 1
    assert cleaned[0].url == "https://example.com/101"


# --- 2. Salary Normalization ---


def test_salary_period_detection_and_conversion():
    assert detect_salary_period(45, 60, "Contract role $45/hr", "USD") == "hourly"
    assert annualize_salary(50, "hourly") == 104000.0

    assert detect_salary_period(5000, 6500, "Paid monthly", "USD") == "monthly"
    assert annualize_salary(6000, "monthly") == 72000.0

    assert detect_salary_period(120000, 140000, "Annual base salary", "USD") == "annual"
    assert convert_currency(100000, "USD", "USD") == 100000.0
    assert convert_currency(100000, "GBP", "USD") > 100000.0


def test_missing_salary_handled_gracefully():
    req = HiringRequest(role="Data Analyst", location="Austin, TX", currency="USD")
    raw = [
        {
            "id": "no-sal-1",
            "title": "Data Analyst",
            "company": {"display_name": "NoPay Inc"},
            "location": {"display_name": "Austin, TX"},
            "description": "SQL and Python required for business reporting.",
            "salary_min": None,
            "salary_max": None,
            "_currency": "USD",
        }
    ]
    cleaned, _, _ = clean_and_dedupe_postings(raw, req)
    batch = analyze_batch(0, cleaned)
    _, salary, _, quality = merge_batch_results([batch], "USD", 1, 0, 0)
    assert salary.postings_with_salary == 0
    assert salary.median_salary is None
    assert salary.disclosure_percentage == 0.0
    assert quality.overall_confidence == "Low"


# --- 3. Skill Synonym Merging & Single Count Per Posting ---


def test_skill_synonym_merging_counted_once():
    text = "Strong Postgres, PostgreSQL, psql, PowerBI, Power BI, JS and JavaScript experience."
    cats, variants = extract_skills_from_text(text)
    assert "PostgreSQL" in cats
    assert "Power BI" in cats
    assert "JavaScript" in cats

    req = HiringRequest(role="Data Analyst", location="Bangalore", currency="INR")
    raw = [
        {
            "id": "s1",
            "title": "Data Analyst",
            "company": {"display_name": "DataCo"},
            "location": {"display_name": "Bangalore"},
            "description": text,
            "_currency": "INR",
        }
    ]
    cleaned, _, _ = clean_and_dedupe_postings(raw, req)
    batch = analyze_batch(0, cleaned)
    assert batch["skill_counts"]["PostgreSQL"] == 1
    assert batch["skill_counts"]["Power BI"] == 1
    assert batch["skill_counts"]["JavaScript"] == 1


# --- 4. >200 Postings Parallel Batch Aggregation (Exact Global Median) ---


def test_global_median_not_average_of_batch_medians():
    # Intentionally skewed batches so naive average(batch_medians) != true global median
    req = HiringRequest(role="Software Engineer", location="Austin, TX", currency="USD")
    raw: list[dict] = []
    # Batch 1: 120 postings around $80k
    for i in range(120):
        raw.append(
            {
                "id": f"b1-{i}",
                "title": f"Software Engineer Level {i}",
                "company": {"display_name": f"Company A{i}"},
                "location": {"display_name": "Austin, TX"},
                "description": f"Software Engineer role #{i} using Python, Docker, SQL, and AWS.",
                "salary_min": 78000 + i * 20,
                "salary_max": 82000 + i * 20,
                "redirect_url": f"https://example.com/b1-{i}",
                "_currency": "USD",
            }
        )
    # Batch 2: 110 postings around $180k
    for i in range(110):
        raw.append(
            {
                "id": f"b2-{i}",
                "title": f"Senior Software Engineer {i}",
                "company": {"display_name": f"Company B{i}"},
                "location": {"display_name": "Austin, TX"},
                "description": f"Senior Software Engineer role #{i} using Python, Kubernetes, Postgres, and React.",
                "salary_min": 175000 + i * 100,
                "salary_max": 185000 + i * 100,
                "redirect_url": f"https://example.com/b2-{i}",
                "_currency": "USD",
            }
        )

    cleaned, _, _ = clean_and_dedupe_postings(raw, req)
    assert len(cleaned) == 230

    batches = [cleaned[i : i + 50] for i in range(0, len(cleaned), 50)]
    results = [analyze_batch(idx, b) for idx, b in enumerate(batches)]
    skills, salary, demand, quality = merge_batch_results(results, "USD", len(raw), 0, 0)

    expected_obs = [(p.salary_min_annual + p.salary_max_annual) / 2 for p in cleaned]
    assert salary.median_salary == round(float(np.median(expected_obs)), 2)
    assert demand.unique_postings == 230
    assert skills.top_skills[0].name == "Python"
    assert quality.overall_confidence == "High"


# --- 5. LangGraph Clear Flow & Ambiguous HITL Pause/Resume ---


def test_clear_request_skips_clarification_and_completes():
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    config = {"configurable": {"thread_id": "test-clear-1"}}

    req = HiringRequest(role="Data Analyst", location="Bangalore", currency="INR")
    out1 = graph.invoke(
        {"analysis_id": "clear-1", "thread_id": "test-clear-1", "request": req, "worker_statuses": {}, "errors": [], "warnings": []},
        config=config,
    )
    # Skipped clarification -> paused directly at search_plan_approval
    snap = graph.get_state(config)
    assert snap.tasks[0].interrupts[0].value["type"] == "search_plan_approval"
    assert out1["is_request_clear"] is True

    # Approve search plan and complete
    out2 = graph.invoke(Command(resume={"type": "search_plan_approval", "approved": True}), config=config)
    brief = out2["final_brief"]
    assert isinstance(brief, MarketBrief)
    assert brief.role == "Data Analyst"
    assert brief.demand.unique_postings > 0
    assert brief.hiring_outlook in ("Favourable", "Competitive", "Hard to fill")
    assert "Talent Market Brief" in out2["markdown_report"]


def test_ambiguous_request_pauses_resumes_and_edits_plan():
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    config = {"configurable": {"thread_id": "test-ambig-1"}}

    req = HiringRequest(role="Engineer", location="Texas", currency="USD")
    graph.invoke(
        {"analysis_id": "ambig-1", "thread_id": "test-ambig-1", "request": req, "worker_statuses": {}, "errors": [], "warnings": []},
        config=config,
    )

    # First interrupt MUST be clarification
    snap1 = graph.get_state(config)
    intr1 = snap1.tasks[0].interrupts[0].value
    assert intr1["type"] == "clarification"
    assert 1 <= len(intr1["questions"]) <= 3

    # Resume with answers -> advances to search_plan_approval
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
    snap2 = graph.get_state(config)
    intr2 = snap2.tasks[0].interrupts[0].value
    assert intr2["type"] == "search_plan_approval"
    edited_plan = dict(intr2["search_plan"])
    edited_plan["title_variants"] = ["Senior Software Engineer", "Backend Engineer"]

    # Resume with edited plan -> completes
    out3 = graph.invoke(
        Command(
            resume={
                "type": "search_plan_approval",
                "approved": True,
                "search_plan": edited_plan,
            }
        ),
        config=config,
    )
    brief = out3["final_brief"]
    assert brief.role == "Software Engineer"
    assert brief.location == "Austin, TX"
    assert len(brief.run_notes.clarification_questions) >= 2
    assert brief.run_notes.clarification_answers["role_specialization"] == "Software Engineer"


# --- 6. Bounded Search Retry Loop ---


def test_bounded_search_retries_at_most_twice(monkeypatch):
    def fake_sparse_jobs(*args, **kwargs):
        return {
            "source": "mock_fixture",
            "count": 2,
            "results": generate_mock_postings("Quantum Botanist", "Mars City", count=2, seed_suffix=str(kwargs.get("page"))),
            "error": None,
        }

    monkeypatch.setattr("app.agent.nodes.execute_jobs_tool", fake_sparse_jobs)
    graph = build_scout_graph(checkpointer=MemorySaver(), store=InMemoryStore())
    config = {"configurable": {"thread_id": "test-retry-1"}}

    req = HiringRequest(role="Quantum Botanist", location="Mars City", currency="USD")
    graph.invoke(
        {"analysis_id": "retry-1", "thread_id": "test-retry-1", "request": req, "worker_statuses": {}, "errors": [], "warnings": []},
        config=config,
    )
    out = graph.invoke(Command(resume={"type": "search_plan_approval", "approved": True}), config=config)
    # Initial attempt (1) + max 2 broaden retries = 3 attempts total
    assert out["search_attempt"] == 3
    assert out["final_brief"].run_notes.search_attempts == 3


# --- 7. Adzuna Client Mocked Integration & Error Handling ---


def test_adzuna_client_retries_429_and_succeeds():
    cfg = Settings(
        adzuna_app_id="demo-id",
        adzuna_app_key="demo-key",
        adzuna_max_retries=2,
        adzuna_rate_limit_rps=20.0,
    )
    client = AdzunaClient(settings=cfg)

    resp_429 = MagicMock(status_code=429)
    resp_200 = MagicMock(status_code=200)
    resp_200.json.return_value = {"results": [{"id": "a1", "title": "Data Analyst"}]}
    resp_200.raise_for_status = MagicMock()

    with patch("app.services.adzuna_client.httpx.Client") as mock_http, patch("app.services.adzuna_client.time.sleep"):
        mock_http.return_value.__enter__.return_value.get.side_effect = [resp_429, resp_200]
        rows = client.search_jobs(what="Data Analyst", where="Austin, TX", country="us")
        assert len(rows) == 1
        assert rows[0]["_source"] == "adzuna"


def test_adzuna_client_handles_timeout():
    cfg = Settings(
        adzuna_app_id="demo-id",
        adzuna_app_key="demo-key",
        adzuna_max_retries=1,
        adzuna_rate_limit_rps=20.0,
    )
    client = AdzunaClient(settings=cfg)
    with patch("app.services.adzuna_client.httpx.Client") as mock_http:
        mock_http.return_value.__enter__.return_value.get.side_effect = httpx.TimeoutException("timed out")
        with pytest.raises(AdzunaClientError):
            client.search_jobs(what="Data Analyst", where="Austin, TX", country="us")


# --- 8. FastAPI End-to-End Test ---


def test_fastapi_endpoints_end_to_end():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    Base.metadata.create_all(bind=engine)

    app = create_app()

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    client = TestClient(app)

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Start ambiguous request
    res = client.post("/api/analyses", json={"role": "Engineer", "location": "Texas"})
    assert res.status_code == 201
    aid = res.json()["id"]
    assert res.json()["status"] == "awaiting_input"
    assert res.json()["pending_interrupt"]["type"] == "clarification"

    # Resume clarification
    r1 = client.post(
        f"/api/analyses/{aid}/resume",
        json={
            "type": "clarification",
            "answers": {"role_specialization": "Software Engineer", "location_scope": "Austin, TX"},
        },
    )
    assert r1.status_code == 200
    assert r1.json()["pending_interrupt"]["type"] == "search_plan_approval"

    # Resume search plan approval
    r2 = client.post(
        f"/api/analyses/{aid}/resume",
        json={"type": "search_plan_approval", "approved": True},
    )
    assert r2.status_code == 200
    assert r2.json()["status"] == "completed"

    # Fetch report & postings
    report = client.get(f"/api/analyses/{aid}/report")
    assert report.status_code == 200
    assert report.json()["brief"]["role"] == "Software Engineer"
    assert len(report.json()["markdown_report"]) > 100

    postings = client.get(f"/api/analyses/{aid}/postings")
    assert postings.status_code == 200
    assert postings.json()["total"] > 0
