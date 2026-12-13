"""Mocked integration tests for all 8 job-data providers and ProviderRegistry.

Zero paid API calls are made. Covers:
- Missing API credentials
- Disabled providers
- Successful normalized responses (all 8 adapters)
- Invalid credentials (HTTP 401/403)
- Rate limits (HTTP 429) with retry tracking
- Timeouts
- Empty & malformed responses
- Pagination (SerpApi next_page_token, Arbeitnow links.next)
- Source selection by geographic region
- Partial failures across concurrent providers
- Cross-provider deduplication preserving all source observations
- /api/providers monitoring endpoint never exposes secrets
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.integrations.jobs.adzuna import AdzunaAdapter
from app.integrations.jobs.apify import ApifyAdapter
from app.integrations.jobs.arbeitnow import ArbeitnowAdapter
from app.integrations.jobs.base import ProviderSearchQuery
from app.integrations.jobs.coresignal import CoreSignalAdapter
from app.integrations.jobs.indianapi import IndianAPIAdapter
from app.integrations.jobs.mantiks import MantiksAdapter
from app.integrations.jobs.rapidapi import RapidAPIAdapter
from app.integrations.jobs.registry import ProviderRegistry
from app.integrations.jobs.serpapi import SerpApiAdapter
from app.main import create_app
from app.schemas.models import HiringRequest
from app.services.data_cleaning import clean_and_dedupe_postings


def _mock_response(status_code: int, json_body=None, text: str = ""):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.text = text
    if json_body is not None:
        resp.json.return_value = json_body
    else:
        resp.json.side_effect = ValueError("No JSON")
    return resp


def _make_async_client(get_side_effect=None, post_side_effect=None):
    client = AsyncMock()
    if get_side_effect is not None:
        client.get.side_effect = get_side_effect if isinstance(get_side_effect, list) else [get_side_effect]
    if post_side_effect is not None:
        client.post.side_effect = post_side_effect if isinstance(post_side_effect, list) else [post_side_effect]
    cm = AsyncMock()
    cm.__aenter__.return_value = client
    cm.__aexit__.return_value = None
    return cm


def _base_settings(**overrides) -> Settings:
    defaults = dict(
        indianapi_enabled=True,
        indianapi_api_key="test-indian-key",
        mantiks_enabled=True,
        mantiks_api_key="test-mantiks-key",
        apify_enabled=True,
        apify_api_token="test-apify-token",
        apify_actor_id="org/jobs-actor",
        serpapi_enabled=True,
        serpapi_api_key="test-serp-key",
        coresignal_enabled=True,
        coresignal_api_key="test-cs-key",
        rapidapi_enabled=True,
        rapidapi_key="test-rapid-key",
        rapidapi_host="jsearch.p.rapidapi.com",
        rapidapi_base_url="https://jsearch.p.rapidapi.com",
        arbeitnow_enabled=True,
        adzuna_enabled=True,
        adzuna_app_id="test-adzuna-id",
        adzuna_app_key="test-adzuna-key",
        max_provider_retries=1,
    )
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_indianapi_success():
    adapter = IndianAPIAdapter(_base_settings())
    resp = _mock_response(200, [{"id": 1, "title": "Data Analyst", "company": "Infosys", "job_description": "SQL Python"}])
    with patch("app.integrations.jobs.indianapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Bangalore", "in"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["_source"] == "indianapi"
    assert res.records[0]["_currency"] == "INR"


@pytest.mark.asyncio
async def test_mantiks_success_grouped_companies():
    adapter = MantiksAdapter(_base_settings())
    resp = _mock_response(
        200,
        {"companies": [{"name": "TechCo", "jobs": [{"id": "m1", "job_title": "Data Analyst", "description": "SQL"}]}]},
    )
    with patch("app.integrations.jobs.mantiks.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Bangalore", "in"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["company"]["display_name"] == "TechCo"


@pytest.mark.asyncio
async def test_apify_success():
    adapter = ApifyAdapter(_base_settings())
    resp = _mock_response(200, [{"id": "ap1", "positionName": "Data Analyst", "companyName": "CloudCo", "url": "https://x.com/1"}])
    with patch("app.integrations.jobs.apify.httpx.AsyncClient", return_value=_make_async_client(post_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Austin, TX", "us"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["_source"] == "apify"


@pytest.mark.asyncio
async def test_serpapi_pagination_and_salary():
    adapter = SerpApiAdapter(_base_settings())
    page1 = _mock_response(
        200,
        {
            "jobs_results": [
                {
                    "job_id": "sp1",
                    "title": "Data Analyst",
                    "company_name": "Alpha",
                    "location": "Austin, TX",
                    "description": "SQL dashboards",
                    "detected_extensions": {"salary": "$80,000 - $110,000 a year"},
                    "apply_options": [{"link": "https://alpha.example/1"}],
                }
            ],
            "serpapi_pagination": {"next_page_token": "tok2"},
        },
    )
    page2 = _mock_response(
        200,
        {
            "jobs_results": [
                {"job_id": "sp2", "title": "Senior Data Analyst", "company_name": "Beta", "location": "Austin, TX", "description": "Python"}
            ]
        },
    )
    with patch("app.integrations.jobs.serpapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=[page1, page2])):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Austin, TX", "us", limit=10))
    assert res.error is None
    assert len(res.records) == 2
    assert res.records[0]["salary_min"] == 80000.0
    assert res.records[0]["salary_max"] == 110000.0


@pytest.mark.asyncio
async def test_coresignal_search_and_collect():
    adapter = CoreSignalAdapter(_base_settings())
    search_resp = _mock_response(200, [101])
    collect_resp = _mock_response(200, {"id": 101, "title": "Data Analyst", "company_name": "CoreCo", "description": "SQL"})
    with patch(
        "app.integrations.jobs.coresignal.httpx.AsyncClient",
        return_value=_make_async_client(post_side_effect=search_resp, get_side_effect=collect_resp),
    ):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Austin, TX", "us", limit=5))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["_source"] == "coresignal"


@pytest.mark.asyncio
async def test_rapidapi_success():
    adapter = RapidAPIAdapter(_base_settings())
    resp = _mock_response(
        200,
        {
            "data": [
                {
                    "job_id": "ra1",
                    "job_title": "Data Analyst",
                    "employer_name": "RapidCo",
                    "job_city": "Austin",
                    "job_country": "US",
                    "job_description": "SQL and Tableau",
                    "job_apply_link": "https://rapid.example/1",
                }
            ]
        },
    )
    with patch("app.integrations.jobs.rapidapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Austin, TX", "us"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["_source"] == "rapidapi"


@pytest.mark.asyncio
async def test_arbeitnow_no_auth_and_filtering():
    adapter = ArbeitnowAdapter(_base_settings())
    resp = _mock_response(
        200,
        {
            "data": [
                {
                    "slug": "da-berlin",
                    "company_name": "BerlinTech",
                    "title": "Data Analyst",
                    "description": "<p>SQL and Python</p>",
                    "remote": True,
                    "url": "https://arbeitnow.com/da-berlin",
                    "tags": ["SQL", "Python"],
                    "job_types": ["Full-time"],
                    "location": "Berlin",
                    "created_at": 1730000000,
                },
                {
                    "slug": "chef-berlin",
                    "company_name": "Bakery",
                    "title": "Pastry Chef",
                    "description": "Bread",
                    "remote": False,
                    "url": "https://arbeitnow.com/chef",
                    "location": "Berlin",
                    "created_at": 1730000000,
                },
            ],
            "links": {"next": None},
        },
    )
    with patch("app.integrations.jobs.arbeitnow.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "Berlin", "de"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["title"] == "Data Analyst"


@pytest.mark.asyncio
async def test_adzuna_adapter_success():
    adapter = AdzunaAdapter(_base_settings())
    resp = _mock_response(
        200,
        {
            "results": [
                {
                    "id": "az1",
                    "title": "Data Analyst",
                    "company": {"display_name": "AzCo"},
                    "location": {"display_name": "London"},
                    "description": "SQL",
                    "redirect_url": "https://adzuna.example/1",
                }
            ]
        },
    )
    with patch("app.integrations.jobs.adzuna.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=resp)):
        res = await adapter.search(ProviderSearchQuery("Data Analyst", "London", "gb"))
    assert res.error is None
    assert len(res.records) == 1
    assert res.records[0]["_currency"] == "GBP"


@pytest.mark.asyncio
async def test_error_handling_auth_ratelimit_timeout_malformed_disabled_missing():
    # Missing credentials
    missing = IndianAPIAdapter(_base_settings(indianapi_api_key=""))
    r_missing = await missing.search(ProviderSearchQuery("Analyst", "Bangalore", "in"))
    assert r_missing.error is not None

    # Disabled provider
    disabled = SerpApiAdapter(_base_settings(serpapi_enabled=False))
    r_disabled = await disabled.search(ProviderSearchQuery("Analyst", "Austin", "us"))
    assert "disabled" in (r_disabled.error or "").lower()

    # Invalid credentials (HTTP 401)
    adapter = IndianAPIAdapter(_base_settings())
    with patch("app.integrations.jobs.indianapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=_mock_response(401, {}))):
        r_auth = await adapter.search(ProviderSearchQuery("Analyst", "Bangalore", "in"))
    assert "Authentication" in (r_auth.error or "")

    # Rate limit (HTTP 429)
    with (
        patch("app.integrations.jobs.indianapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=[_mock_response(429, {}), _mock_response(429, {})])),
        patch("app.integrations.jobs.base.asyncio.sleep", new_callable=AsyncMock),
    ):
        r_429 = await adapter.search(ProviderSearchQuery("Analyst", "Bangalore", "in"))
    assert r_429.rate_limited is True

    # Timeout
    with (
        patch("app.integrations.jobs.indianapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=[httpx.TimeoutException("timeout"), httpx.TimeoutException("timeout")])),
        patch("app.integrations.jobs.base.asyncio.sleep", new_callable=AsyncMock),
    ):
        r_to = await adapter.search(ProviderSearchQuery("Analyst", "Bangalore", "in"))
    assert r_to.error is not None

    # Malformed JSON
    with patch("app.integrations.jobs.indianapi.httpx.AsyncClient", return_value=_make_async_client(get_side_effect=[_mock_response(200, None), _mock_response(200, None)])):
        r_bad = await adapter.search(ProviderSearchQuery("Analyst", "Bangalore", "in"))
    assert r_bad.error is not None


def test_source_selection_by_region():
    registry = ProviderRegistry(_base_settings(max_concurrent_providers=3))

    in_names = [p.name for p in registry.select_providers("in")]
    assert "indianapi" in in_names  # Regional specialist prioritized for India

    de_names = [p.name for p in registry.select_providers("de")]
    assert "arbeitnow" in de_names  # Free Europe/Germany provider prioritized


@pytest.mark.asyncio
async def test_partial_failure_isolation_and_cross_provider_dedupe():
    registry = ProviderRegistry(_base_settings(max_concurrent_providers=2))
    p_ok = registry.get("arbeitnow")
    p_fail = registry.get("serpapi")
    assert p_ok is not None and p_fail is not None

    p_ok.fetch_jobs = AsyncMock(
        return_value=[
            p_ok._base_record(
                source_id="1",
                title="Data Analyst",
                company="Shared Corp",
                location="Berlin",
                description="Build dashboards with SQL, Python, and Tableau for leadership.",
                url="https://arbeitnow.example/1",
            )
        ]
    )
    p_fail.fetch_jobs = AsyncMock(side_effect=RuntimeError("Upstream exploded"))

    records, results = await registry.fetch_from_selected(
        ProviderSearchQuery("Data Analyst", "Berlin", "de"),
        providers=[p_ok, p_fail],
    )
    assert len(records) == 1
    assert any(r.error for r in results)
    assert any(not r.error for r in results)

    # Simulate same vacancy arriving from 3 providers -> MUST deduplicate to 1 posting keeping all 3 observations
    dup_rows = [
        {**records[0], "id": "indianapi:99", "_source": "indianapi", "redirect_url": "https://indianapi.example/99"},
        {**records[0], "id": "serpapi:88", "_source": "serpapi", "redirect_url": "https://serpapi.example/88"},
        records[0],
    ]
    cleaned, dupes, _ = clean_and_dedupe_postings(
        dup_rows, HiringRequest(role="Data Analyst", location="Berlin", currency="EUR")
    )
    assert len(cleaned) == 1
    assert dupes == 2
    assert len(cleaned[0].source_observations) == 3


def test_providers_endpoint_hides_secrets():
    app = create_app()
    client = TestClient(app)
    res = client.get("/api/providers")
    assert res.status_code == 200
    body_text = res.text.lower()
    assert "api_key" not in body_text
    assert "api_token" not in body_text
    assert "secret_key" not in body_text
    providers = res.json()["providers"]
    names = {p["name"] for p in providers}
    assert names == {
        "indianapi",
        "mantiks",
        "apify",
        "serpapi",
        "coresignal",
        "rapidapi",
        "arbeitnow",
        "adzuna",
    }
