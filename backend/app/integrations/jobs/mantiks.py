"""Mantiks Job Postings API adapter (https://mantiks.io/job-postings-api/india).

Verified endpoint: GET {MANTIKS_BASE_URL}/company/search
Auth header:       X-API-KEY: <MANTIKS_API_KEY>
Note: Exact response fields and credit billing vary by account tier; verify live
against an active Mantiks API key.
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


class MantiksAdapter(JobProviderAdapter):
    name = "mantiks"
    auth_required = True
    supported_regions = ["in", "global"]
    cost_tier = "credit-based"
    priority = 25

    @property
    def enabled(self) -> bool:
        return self.settings.mantiks_enabled

    @property
    def configured(self) -> bool:
        return bool(self.settings.mantiks_api_key.strip() and self.settings.mantiks_base_url)

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "MANTIKS_API_KEY or MANTIKS_BASE_URL is missing")

        url = f"{self.settings.mantiks_base_url}/company/search"
        headers = {
            "X-API-KEY": self.settings.mantiks_api_key,
            "Accept": "application/json",
        }
        params: dict[str, Any] = {
            "job_title": query.job_title,
            "job_location": query.location,
            "age_in_days": query.max_days_old,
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

        rows = self._extract_jobs(payload)
        currency = "INR" if query.country_code.lower() == "in" else "USD"
        records: list[dict[str, Any]] = []
        for idx, item in enumerate(rows):
            title = str(item.get("job_title") or item.get("title") or "").strip()
            if not title:
                continue
            company = item.get("company_name") or item.get("company") or "Unknown Employer"
            if isinstance(company, dict):
                company = company.get("name") or company.get("display_name") or "Unknown Employer"
            records.append(
                self._base_record(
                    source_id=str(item.get("job_id") or item.get("id") or idx),
                    title=title,
                    company=str(company),
                    location=str(item.get("location") or item.get("job_location") or query.location),
                    description=str(item.get("description") or item.get("job_description") or ""),
                    url=str(item.get("job_url") or item.get("url") or ""),
                    posted_at=item.get("date_creation") or item.get("posted_at"),
                    currency=currency,
                    provider_meta={"endpoint": "company/search"},
                )
            )
        return records

    @staticmethod
    def _extract_jobs(payload: Any) -> list[dict[str, Any]]:
        if isinstance(payload, list):
            return [r for r in payload if isinstance(r, dict)]
        if not isinstance(payload, dict):
            return []
        for key in ("jobs", "results", "data"):
            val = payload.get(key)
            if isinstance(val, list):
                return [r for r in val if isinstance(r, dict)]
        # Mantiks /company/search may group jobs under companies[]
        companies = payload.get("companies")
        if isinstance(companies, list):
            flattened: list[dict[str, Any]] = []
            for comp in companies:
                if not isinstance(comp, dict):
                    continue
                comp_name = comp.get("name") or comp.get("company_name") or "Unknown Employer"
                for job in comp.get("jobs") or []:
                    if isinstance(job, dict):
                        j = dict(job)
                        j.setdefault("company_name", comp_name)
                        flattened.append(j)
            return flattened
        return []
