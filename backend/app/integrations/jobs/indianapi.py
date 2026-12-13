"""IndianAPI Jobs adapter (https://indianapi.in/documentation/jobs-api).

Verified endpoint: GET {INDIANAPI_BASE_URL}/jobs
Auth header:       X-Api-Key: <INDIANAPI_API_KEY>
Query params:      limit, title, location, company, experience, job_type
Response shape:    JSON array of {id, title, company, about_company, job_description, job_title, job_type}
"""

from __future__ import annotations

from typing import Any

import httpx

from app.integrations.jobs.base import (
    JobProviderAdapter,
    ProviderConfigError,
    ProviderResponseError,
    ProviderSearchQuery,
    ProviderTimeoutError,
)


class IndianAPIAdapter(JobProviderAdapter):
    name = "indianapi"
    auth_required = True
    supported_regions = ["in"]
    cost_tier = "paid/freemium"
    priority = 15

    @property
    def enabled(self) -> bool:
        return self.settings.indianapi_enabled

    @property
    def configured(self) -> bool:
        return bool(self.settings.indianapi_api_key.strip() and self.settings.indianapi_base_url)

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "INDIANAPI_API_KEY or INDIANAPI_BASE_URL is missing")

        url = f"{self.settings.indianapi_base_url}/jobs"
        headers = {"X-Api-Key": self.settings.indianapi_api_key, "Accept": "application/json"}
        params: dict[str, Any] = {
            "title": query.job_title,
            "location": query.location,
            "limit": min(max(query.limit, 1), self.settings.max_postings_per_provider),
        }

        try:
            async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
                response = await client.get(url, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, "Request timed out") from exc

        self._raise_for_status(response)

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderResponseError(self.name, "Invalid JSON response") from exc

        if not isinstance(payload, list):
            if isinstance(payload, dict) and isinstance(payload.get("jobs"), list):
                payload = payload["jobs"]
            else:
                raise ProviderResponseError(self.name, "Expected JSON array of jobs")

        records: list[dict[str, Any]] = []
        for idx, item in enumerate(payload):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or item.get("job_title") or "").strip()
            if not title:
                continue
            records.append(
                self._base_record(
                    source_id=str(item.get("id") or idx),
                    title=title,
                    company=str(item.get("company") or "Unknown Employer"),
                    location=str(item.get("location") or query.location),
                    description=str(item.get("job_description") or item.get("about_company") or ""),
                    url=str(item.get("apply_link") or item.get("url") or ""),
                    currency="INR",
                    provider_meta={"job_type": item.get("job_type"), "job_title_raw": item.get("job_title")},
                )
            )
        return records
