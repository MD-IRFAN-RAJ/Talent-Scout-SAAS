"""RapidAPI configurable job-search adapter.

Headers: X-RapidAPI-Key, X-RapidAPI-Host
Note: RapidAPI is an API marketplace; exact endpoint and payload depend on the
subscribed API configured via `RAPIDAPI_BASE_URL` and `RAPIDAPI_HOST`. This
adapter supports the widely used JSearch-style `/search` response shape.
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


class RapidAPIAdapter(JobProviderAdapter):
    name = "rapidapi"
    auth_required = True
    supported_regions = ["global"]
    cost_tier = "marketplace-tiered"
    priority = 55

    @property
    def enabled(self) -> bool:
        return self.settings.rapidapi_enabled

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.rapidapi_key.strip()
            and self.settings.rapidapi_host.strip()
            and self.settings.rapidapi_base_url
        )

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(
                self.name, "RAPIDAPI_KEY, RAPIDAPI_HOST, or RAPIDAPI_BASE_URL is missing"
            )

        url = f"{self.settings.rapidapi_base_url}/search"
        headers = {
            "X-RapidAPI-Key": self.settings.rapidapi_key,
            "X-RapidAPI-Host": self.settings.rapidapi_host,
            "Accept": "application/json",
        }
        params: dict[str, Any] = {
            "query": f"{query.job_title} in {query.location}".strip(),
            "page": str(query.page),
            "num_pages": "1",
        }

        try:
            async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
                response = await client.get(url, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, "RapidAPI request timed out") from exc

        self._raise_for_status(response)

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderResponseError(self.name, "Invalid JSON from RapidAPI") from exc

        rows = payload.get("data") if isinstance(payload, dict) else payload
        if not isinstance(rows, list):
            raise ProviderResponseError(self.name, "Expected 'data' list in RapidAPI response")

        records: list[dict[str, Any]] = []
        for idx, item in enumerate(rows[: self.settings.max_postings_per_provider]):
            if not isinstance(item, dict):
                continue
            title = str(item.get("job_title") or item.get("title") or "").strip()
            if not title:
                continue
            city = item.get("job_city") or ""
            country = item.get("job_country") or ""
            loc = ", ".join(p for p in (city, country) if p) or str(item.get("location") or query.location)
            records.append(
                self._base_record(
                    source_id=str(item.get("job_id") or item.get("id") or idx),
                    title=title,
                    company=str(item.get("employer_name") or item.get("company") or "Unknown Employer"),
                    location=loc,
                    description=str(item.get("job_description") or item.get("description") or ""),
                    url=str(item.get("job_apply_link") or item.get("url") or ""),
                    posted_at=item.get("job_posted_at_datetime_utc") or item.get("posted_at"),
                    salary_min=item.get("job_min_salary"),
                    salary_max=item.get("job_max_salary"),
                    currency=str(item.get("job_salary_currency") or "USD"),
                    is_remote=bool(item.get("job_is_remote", False)),
                    provider_meta={"host": self.settings.rapidapi_host},
                )
            )
        return records
