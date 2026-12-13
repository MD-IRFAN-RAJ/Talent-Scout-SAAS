"""LangChain `@tool` wrapper exposing the Adzuna Jobs API for model tool calling."""

from __future__ import annotations

import json
from typing import Any

from langchain_core.tools import tool

from app.core.config import get_settings
from app.core.logging import get_logger
from app.services.adzuna_client import AdzunaClientError, get_adzuna_client, infer_country_code
from app.services.mock_fixtures import generate_mock_postings

logger = get_logger(__name__)


@tool
def search_adzuna_jobs(
    job_title: str,
    location: str,
    country_code: str = "",
    max_days_old: int = 30,
    results_per_page: int = 50,
    page: int = 1,
) -> str:
    """Search real job postings via the Adzuna Jobs API.

    Args:
        job_title: Target job title or keyword query (e.g., "Data Analyst").
        location: Geographic filter such as a city, state, or country.
        country_code: Optional 2-letter Adzuna country code (us, in, gb, ca, au, de, etc.).
        max_days_old: Maximum posting age in days (7-180).
        results_per_page: Postings to fetch per page (1-50).
        page: 1-based result page index.

    Returns:
        JSON string containing `source`, `count`, `results`, and optional `error`.
    """
    settings = get_settings()
    cc = (country_code or infer_country_code(location, settings.adzuna_default_country)).lower()

    if settings.use_mock_jobs:
        rows = generate_mock_postings(
            what=job_title,
            where=location,
            country=cc,
            count=min(results_per_page, 40),
            max_days_old=max_days_old,
            seed_suffix=f"p{page}",
        )
        return json.dumps({"source": "mock_fixture", "count": len(rows), "results": rows, "error": None})

    if not settings.has_adzuna_credentials:
        return json.dumps(
            {
                "source": "error",
                "count": 0,
                "results": [],
                "error": "ADZUNA_APP_ID / ADZUNA_APP_KEY not configured",
            }
        )

    try:
        client = get_adzuna_client()
        rows = client.search_jobs(
            what=job_title,
            where=location,
            country=cc,
            page=page,
            results_per_page=results_per_page,
            max_days_old=max_days_old,
        )
        return json.dumps({"source": "adzuna", "count": len(rows), "results": rows, "error": None})
    except AdzunaClientError as exc:
        logger.warning("search_adzuna_jobs tool error: %s", exc)
        return json.dumps({"source": "error", "count": 0, "results": [], "error": str(exc)})


def execute_jobs_tool(
    job_title: str,
    location: str,
    country_code: str = "",
    max_days_old: int = 30,
    results_per_page: int = 50,
    page: int = 1,
) -> dict[str, Any]:
    """Multi-source retrieval delegating to ProviderRegistry, with mock fallback when enabled."""
    import asyncio
    from app.integrations.jobs.base import ProviderSearchQuery
    from app.integrations.jobs.registry import get_provider_registry

    settings = get_settings()
    cc = (country_code or infer_country_code(location, settings.adzuna_default_country)).lower()

    if settings.use_mock_jobs:
        rows = generate_mock_postings(
            what=job_title,
            where=location,
            country=cc,
            count=min(results_per_page, 40),
            max_days_old=max_days_old,
            seed_suffix=f"p{page}",
        )
        return {"source": "mock_fixture", "count": len(rows), "results": rows, "error": None, "providers_used": ["mock_fixture"]}

    registry = get_provider_registry()
    selected = registry.select_providers(cc)
    if selected:
        query = ProviderSearchQuery(
            job_title=job_title,
            location=location,
            country_code=cc,
            max_days_old=max_days_old,
            limit=results_per_page,
            page=page,
        )
        try:
            records, results = asyncio.run(registry.fetch_from_selected(query, providers=selected))
            errs = [f"{r.provider}: {r.error}" for r in results if r.error]
            sources = [r.provider for r in results if not r.error]
            return {
                "source": ",".join(sources) if sources else "multi_source",
                "count": len(records),
                "results": records,
                "error": "; ".join(errs) if errs else None,
                "providers_used": [a.name for a in selected],
            }
        except RuntimeError:
            # Fallback if called inside an active event loop
            pass

    raw = search_adzuna_jobs.invoke(
        {
            "job_title": job_title,
            "location": location,
            "country_code": country_code,
            "max_days_old": max_days_old,
            "results_per_page": results_per_page,
            "page": page,
        }
    )
    return json.loads(raw)
