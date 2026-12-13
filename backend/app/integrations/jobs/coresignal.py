"""CoreSignal Multi-Source Jobs API v2 adapter.

Verified docs (https://coresignal.com/solutions/jobs-data-api/):
Search:  POST {CORESIGNAL_BASE_URL}/v2/job_multi_source/search/es_dsl
Collect: GET  {CORESIGNAL_BASE_URL}/v2/job_multi_source/collect/{job_id}
Header:  apikey: <CORESIGNAL_API_KEY>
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


class CoreSignalAdapter(JobProviderAdapter):
    name = "coresignal"
    auth_required = True
    supported_regions = ["global"]
    cost_tier = "enterprise-credits"
    priority = 60

    @property
    def enabled(self) -> bool:
        return self.settings.coresignal_enabled

    @property
    def configured(self) -> bool:
        return bool(self.settings.coresignal_api_key.strip() and self.settings.coresignal_base_url)

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        if not self.configured:
            raise ProviderConfigError(self.name, "CORESIGNAL_API_KEY or CORESIGNAL_BASE_URL is missing")

        headers = {
            "apikey": self.settings.coresignal_api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        search_url = f"{self.settings.coresignal_base_url}/v2/job_multi_source/search/es_dsl"
        es_query = {
            "query": {
                "bool": {
                    "must": [{"match": {"title": query.job_title}}],
                    "should": [{"match": {"location": query.location}}],
                }
            }
        }
        max_collect = min(max(query.limit, 1), 20, self.settings.max_postings_per_provider)

        async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
            try:
                search_resp = await client.post(search_url, headers=headers, json=es_query)
            except httpx.TimeoutException as exc:
                raise ProviderTimeoutError(self.name, "CoreSignal search timed out") from exc

            self._raise_for_status(search_resp)

            try:
                job_ids = search_resp.json()
            except ValueError as exc:
                raise ProviderResponseError(self.name, "Invalid JSON from CoreSignal search") from exc

            if not isinstance(job_ids, list):
                raise ProviderResponseError(self.name, "Expected list of job IDs from CoreSignal search")

            records: list[dict[str, Any]] = []
            for jid in job_ids[:max_collect]:
                collect_url = f"{self.settings.coresignal_base_url}/v2/job_multi_source/collect/{jid}"
                try:
                    c_resp = await client.get(collect_url, headers=headers)
                except httpx.TimeoutException:
                    continue
                if c_resp.status_code != 200:
                    continue
                try:
                    item = c_resp.json()
                except ValueError:
                    continue
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                if not title:
                    continue
                records.append(
                    self._base_record(
                        source_id=str(item.get("id") or jid),
                        title=title,
                        company=str(item.get("company_name") or "Unknown Employer"),
                        location=str(item.get("location") or query.location),
                        description=str(item.get("description") or ""),
                        url=str(item.get("url") or item.get("external_url") or ""),
                        posted_at=item.get("created") or item.get("last_updated"),
                        provider_meta={"source_id": jid, "seniority": item.get("seniority")},
                    )
                )
            return records
