"""Adzuna Jobs API v1 async adapter (optional additional provider).

Verified endpoint: GET {ADZUNA_BASE_URL}/{country}/search/{page}
Auth params:       app_id, app_key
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
from app.services.adzuna_client import CURRENCY_BY_COUNTRY, infer_country_code


class AdzunaAdapter(JobProviderAdapter):
    name = "adzuna"
    auth_required = True
    supported_regions = ["us", "gb", "in", "ca", "au", "de", "fr", "nl", "sg"]
    cost_tier = "freemium"
    priority = 30

    @property
    def enabled(self) -> bool:
        return self.settings.adzuna_enabled

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.adzuna_app_id.strip()
            and self.settings.adzuna_app_key.strip()
            and self.settings.adzuna_base_url
        )

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "ADZUNA_APP_ID, ADZUNA_APP_KEY, or ADZUNA_BASE_URL is missing")

        cc = (query.country_code or infer_country_code(query.location, self.settings.adzuna_default_country)).lower()
        url = f"{self.settings.adzuna_base_url}/{cc}/search/{query.page}"
        params = {
            "app_id": self.settings.adzuna_app_id,
            "app_key": self.settings.adzuna_app_key,
            "what": query.job_title,
            "where": query.location,
            "results_per_page": min(max(query.limit, 1), 50),
            "max_days_old": query.max_days_old,
            "content-type": "application/json",
        }

        try:
            async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
                response = await client.get(url, params=params)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, "Adzuna request timed out") from exc

        self._raise_for_status(response)

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderResponseError(self.name, "Invalid JSON from Adzuna") from exc

        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            raise ProviderResponseError(self.name, "Expected 'results' list from Adzuna")

        currency = CURRENCY_BY_COUNTRY.get(cc, "USD")
        records: list[dict[str, Any]] = []
        for idx, item in enumerate(results):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            comp = item.get("company")
            company = comp.get("display_name") if isinstance(comp, dict) else comp
            loc = item.get("location")
            location = loc.get("display_name") if isinstance(loc, dict) else loc
            rec = self._base_record(
                source_id=str(item.get("id") or idx),
                title=title,
                company=str(company or "Unknown Employer"),
                location=str(location or query.location),
                description=str(item.get("description") or ""),
                url=str(item.get("redirect_url") or ""),
                posted_at=item.get("created"),
                salary_min=item.get("salary_min"),
                salary_max=item.get("salary_max"),
                currency=currency,
                provider_meta={"country": cc, "salary_is_predicted": item.get("salary_is_predicted")},
            )
            rec["salary_is_predicted"] = str(item.get("salary_is_predicted") or "0")
            records.append(rec)
        return records
