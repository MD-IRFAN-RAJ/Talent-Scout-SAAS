"""Apify API v2 actor adapter (https://docs.apify.com/api/v2).

Verified endpoint: POST {APIFY_BASE_URL}/actors/{APIFY_ACTOR_ID}/run-sync-get-dataset-items
Auth header:       Authorization: Bearer <APIFY_API_TOKEN>
Note: Apify is an actor execution platform; exact actor input/output fields depend
on the configured `APIFY_ACTOR_ID`.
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


class ApifyAdapter(JobProviderAdapter):
    name = "apify"
    auth_required = True
    supported_regions = ["global"]
    cost_tier = "compute-credits"
    priority = 70

    @property
    def enabled(self) -> bool:
        return self.settings.apify_enabled

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.apify_api_token.strip()
            and self.settings.apify_actor_id.strip()
            and self.settings.apify_base_url
        )

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "APIFY_API_TOKEN, APIFY_ACTOR_ID, or APIFY_BASE_URL is missing")

        actor_id = self.settings.apify_actor_id.strip().replace("/", "~")
        url = f"{self.settings.apify_base_url}/actors/{actor_id}/run-sync-get-dataset-items"
        headers = {
            "Authorization": f"Bearer {self.settings.apify_api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {
            "query": query.job_title,
            "location": query.location,
            "maxItems": min(max(query.limit, 1), self.settings.max_postings_per_provider),
        }

        try:
            async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
                response = await client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.name, "Apify actor run timed out") from exc

        self._raise_for_status(response)

        try:
            items = response.json()
        except ValueError as exc:
            raise ProviderResponseError(self.name, "Invalid JSON dataset returned by Apify") from exc

        if not isinstance(items, list):
            raise ProviderResponseError(self.name, "Expected JSON array of dataset items")

        records: list[dict[str, Any]] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or item.get("positionName") or item.get("jobTitle") or "").strip()
            if not title:
                continue
            records.append(
                self._base_record(
                    source_id=str(item.get("id") or item.get("jobId") or idx),
                    title=title,
                    company=str(item.get("company") or item.get("companyName") or "Unknown Employer"),
                    location=str(item.get("location") or query.location),
                    description=str(item.get("description") or item.get("descriptionText") or ""),
                    url=str(item.get("url") or item.get("jobUrl") or item.get("externalApplyLink") or ""),
                    posted_at=item.get("postedAt") or item.get("publishedAt"),
                    provider_meta={"actor_id": actor_id},
                )
            )
        return records
