"""SerpApi Google Jobs adapter (https://serpapi.com/google-jobs-api).

Verified endpoint: GET {SERPAPI_BASE_URL}/search
Required params:   engine=google_jobs, q, api_key
Pagination:        next_page_token from serpapi_pagination.next_page_token
Response field:    jobs_results[]
"""

from __future__ import annotations

import re
from typing import Any

import httpx

from app.integrations.jobs.base import (
    JobProviderAdapter,
    ProviderConfigError,
    ProviderResponseError,
    ProviderSearchQuery,
    ProviderTimeoutError,
)
from app.services.adzuna_client import CURRENCY_BY_COUNTRY

_MONEY_RE = re.compile(r"([£€$₹]?)\s?([\d,]+(?:\.\d+)?)\s*([kK]?)")


def _parse_salary_text(text: str | None) -> tuple[float | None, float | None]:
    if not text:
        return None, None
    matches = _MONEY_RE.findall(text)
    values: list[float] = []
    for _sym, num_str, suffix in matches[:2]:
        try:
            val = float(num_str.replace(",", ""))
            if suffix.lower() == "k":
                val *= 1000.0
            if val > 0:
                values.append(val)
        except ValueError:
            continue
    if len(values) >= 2:
        return values[0], values[1]
    if len(values) == 1:
        return values[0], values[0]
    return None, None


class SerpApiAdapter(JobProviderAdapter):
    name = "serpapi"
    auth_required = True
    supported_regions = ["global", "us", "in", "gb", "ca", "au", "de", "fr", "nl", "sg"]
    cost_tier = "paid/freemium"
    priority = 20

    @property
    def enabled(self) -> bool:
        return self.settings.serpapi_enabled

    @property
    def configured(self) -> bool:
        return bool(self.settings.serpapi_api_key.strip() and self.settings.serpapi_base_url)

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "SERPAPI_API_KEY or SERPAPI_BASE_URL is missing")

        url = f"{self.settings.serpapi_base_url}/search"
        max_records = min(max(query.limit, 1), self.settings.max_postings_per_provider)
        currency = CURRENCY_BY_COUNTRY.get(query.country_code.lower(), "USD")
        records: list[dict[str, Any]] = []
        next_page_token: str | None = None
        max_pages = 3

        async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
            for _page in range(max_pages):
                params: dict[str, Any] = {
                    "engine": "google_jobs",
                    "q": query.job_title,
                    "location": query.location,
                    "hl": "en",
                    "gl": query.country_code.lower() or "us",
                    "api_key": self.settings.serpapi_api_key,
                }
                if next_page_token:
                    params["next_page_token"] = next_page_token

                try:
                    response = await client.get(url, params=params)
                except httpx.TimeoutException as exc:
                    raise ProviderTimeoutError(self.name, "SerpApi request timed out") from exc

                self._raise_for_status(response)

                try:
                    payload = response.json()
                except ValueError as exc:
                    raise ProviderResponseError(self.name, "Invalid JSON from SerpApi") from exc

                if not isinstance(payload, dict):
                    raise ProviderResponseError(self.name, "Expected JSON object from SerpApi")

                if payload.get("error"):
                    raise ProviderResponseError(self.name, str(payload["error"]))

                jobs = payload.get("jobs_results") or []
                if not isinstance(jobs, list):
                    raise ProviderResponseError(self.name, "'jobs_results' is not a list")

                for idx, item in enumerate(jobs):
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or "").strip()
                    if not title:
                        continue
                    ext = item.get("detected_extensions") or {}
                    sal_min, sal_max = _parse_salary_text(ext.get("salary"))
                    apply_options = item.get("apply_options") or []
                    apply_url = ""
                    if apply_options and isinstance(apply_options[0], dict):
                        apply_url = str(apply_options[0].get("link") or "")

                    records.append(
                        self._base_record(
                            source_id=str(item.get("job_id") or f"{_page}-{idx}"),
                            title=title,
                            company=str(item.get("company_name") or "Unknown Employer"),
                            location=str(item.get("location") or query.location),
                            description=str(item.get("description") or ""),
                            url=apply_url,
                            salary_min=sal_min,
                            salary_max=sal_max,
                            currency=currency,
                            provider_meta={
                                "via": item.get("via"),
                                "posted_at_label": ext.get("posted_at"),
                                "schedule_type": ext.get("schedule_type"),
                            },
                        )
                    )
                    if len(records) >= max_records:
                        return records

                pagination = payload.get("serpapi_pagination") or {}
                next_page_token = pagination.get("next_page_token")
                if not next_page_token:
                    break

        return records
