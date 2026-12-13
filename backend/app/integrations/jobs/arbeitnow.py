"""Arbeitnow public free Job Board API adapter (no authentication required).

Verified endpoint: GET {ARBEITNOW_BASE_URL}/api/job-board-api?page={page}
Response shape:    {data: [{slug, company_name, title, description, remote, url, tags, job_types, location, created_at}], links, meta}
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

import httpx

from app.integrations.jobs.base import (
    JobProviderAdapter,
    ProviderResponseError,
    ProviderSearchQuery,
    ProviderTimeoutError,
)

_HTML_TAG_RE = re.compile(r"<[^>]+>")


class ArbeitnowAdapter(JobProviderAdapter):
    name = "arbeitnow"
    auth_required = False
    supported_regions = ["de", "eu", "gb", "remote"]
    cost_tier = "free"
    priority = 10  # Prefer free no-auth API when region matches

    @property
    def enabled(self) -> bool:
        return self.settings.arbeitnow_enabled

    @property
    def configured(self) -> bool:
        return bool(self.settings.arbeitnow_base_url)

    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        url = f"{self.settings.arbeitnow_base_url}/api/job-board-api"
        title_tokens = [t for t in query.job_title.lower().split() if len(t) > 2]
        loc_lower = query.location.lower()
        max_records = min(max(query.limit, 1), self.settings.max_postings_per_provider)

        records: list[dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=self.settings.provider_timeout_seconds) as client:
            for page in (query.page, query.page + 1):
                try:
                    response = await client.get(url, params={"page": page})
                except httpx.TimeoutException as exc:
                    raise ProviderTimeoutError(self.name, "Arbeitnow request timed out") from exc

                self._raise_for_status(response)

                try:
                    payload = response.json()
                except ValueError as exc:
                    raise ProviderResponseError(self.name, "Invalid JSON from Arbeitnow") from exc

                data = payload.get("data") if isinstance(payload, dict) else None
                if not isinstance(data, list):
                    raise ProviderResponseError(self.name, "Expected 'data' list from Arbeitnow")

                for item in data:
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or "").strip()
                    raw_desc = str(item.get("description") or "")
                    plain_desc = _HTML_TAG_RE.sub(" ", raw_desc)
                    item_loc = str(item.get("location") or "")

                    # Client-side filter since Arbeitnow serves a paginated board feed
                    haystack = f"{title} {plain_desc}".lower()
                    if title_tokens and not any(tok in haystack for tok in title_tokens):
                        continue
                    if loc_lower not in ("remote", "anywhere", "europe", "eu") and item_loc:
                        if loc_lower not in item_loc.lower() and not item.get("remote"):
                            continue

                    created_ts = item.get("created_at")
                    posted_iso = None
                    if isinstance(created_ts, (int, float)):
                        posted_iso = datetime.fromtimestamp(created_ts, tz=timezone.utc).isoformat()

                    records.append(
                        self._base_record(
                            source_id=str(item.get("slug") or item.get("url") or title),
                            title=title,
                            company=str(item.get("company_name") or "Unknown Employer"),
                            location=item_loc or query.location,
                            description=plain_desc,
                            url=str(item.get("url") or ""),
                            posted_at=posted_iso,
                            currency="EUR",
                            is_remote=bool(item.get("remote", False)),
                            skills=[str(t) for t in (item.get("tags") or [])],
                            provider_meta={"job_types": item.get("job_types") or []},
                        )
                    )
                    if len(records) >= max_records:
                        return records

                links = payload.get("links") or {}
                if not links.get("next"):
                    break

        return records
