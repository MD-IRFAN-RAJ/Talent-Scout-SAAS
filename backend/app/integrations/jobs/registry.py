"""Provider Registry, Source Selection Engine, bounded concurrent retrieval, and monitoring."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any

from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.integrations.jobs.adzuna import AdzunaAdapter
from app.integrations.jobs.apify import ApifyAdapter
from app.integrations.jobs.arbeitnow import ArbeitnowAdapter
from app.integrations.jobs.base import (
    JobProviderAdapter,
    ProviderHealthSnapshot,
    ProviderResult,
    ProviderSearchQuery,
)
from app.integrations.jobs.coresignal import CoreSignalAdapter
from app.integrations.jobs.indianapi import IndianAPIAdapter
from app.integrations.jobs.mantiks import MantiksAdapter
from app.integrations.jobs.rapidapi import RapidAPIAdapter
from app.integrations.jobs.serpapi import SerpApiAdapter

logger = get_logger(__name__)


class ProviderRegistry:
    """Central registry managing all 8 job-data API adapters and their health metrics."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._adapters: dict[str, JobProviderAdapter] = {}
        self._health: dict[str, ProviderHealthSnapshot] = {}

        for adapter_cls in (
            ArbeitnowAdapter,
            IndianAPIAdapter,
            SerpApiAdapter,
            MantiksAdapter,
            AdzunaAdapter,
            RapidAPIAdapter,
            CoreSignalAdapter,
            ApifyAdapter,
        ):
            adapter = adapter_cls(self.settings)
            self._adapters[adapter.name] = adapter
            self._health[adapter.name] = ProviderHealthSnapshot(
                name=adapter.name,
                enabled=adapter.enabled,
                configured=adapter.configured,
                auth_required=adapter.auth_required,
                cost_tier=adapter.cost_tier,
                supported_regions=list(adapter.supported_regions),
            )

    @property
    def adapters(self) -> dict[str, JobProviderAdapter]:
        return dict(self._adapters)

    def get(self, name: str) -> JobProviderAdapter | None:
        return self._adapters.get(name)

    def select_providers(
        self,
        country_code: str,
        max_providers: int | None = None,
    ) -> list[JobProviderAdapter]:
        """Source Selection Engine: pick best enabled+configured providers for a region.

        Orders by:
        1. Regional specificity (dedicated regional provider beats generic global)
        2. Priority (free/cost-efficient & high data quality first)
        """
        cc = (country_code or "us").lower()
        limit = max_providers or self.settings.max_concurrent_providers

        candidates: list[JobProviderAdapter] = []
        for adapter in self._adapters.values():
            if not adapter.enabled or not adapter.configured:
                continue
            if not adapter.supports_region(cc):
                continue
            candidates.append(adapter)

        def sort_key(a: JobProviderAdapter) -> tuple[int, int]:
            is_regional_specialist = 0 if (cc in a.supported_regions and "global" not in a.supported_regions) else 1
            return (is_regional_specialist, a.priority)

        candidates.sort(key=sort_key)
        return candidates[:limit]

    async def fetch_from_selected(
        self,
        query: ProviderSearchQuery,
        providers: list[JobProviderAdapter] | None = None,
    ) -> tuple[list[dict[str, Any]], list[ProviderResult]]:
        """Retrieve jobs concurrently from selected providers with isolated failure handling."""
        selected = providers if providers is not None else self.select_providers(query.country_code)
        if not selected:
            return [], []

        semaphore = asyncio.Semaphore(max(1, self.settings.max_concurrent_providers))

        async def _run_one(adapter: JobProviderAdapter) -> ProviderResult:
            async with semaphore:
                return await adapter.search(query)

        results = await asyncio.gather(*[_run_one(a) for a in selected], return_exceptions=False)

        combined_records: list[dict[str, Any]] = []
        for res in results:
            snap = self._health.get(res.provider)
            if snap is not None:
                snap.total_latency_ms += res.latency_ms
                snap.credits_consumed += res.credits_consumed
                if res.rate_limited:
                    snap.rate_limit_hits += 1
                if res.error:
                    snap.failed_requests += 1
                    snap.last_error = res.error
                else:
                    snap.successful_requests += 1
                    snap.records_returned += len(res.records)
                    snap.last_successful_at = datetime.now(timezone.utc).isoformat()
            combined_records.extend(res.records)

        return combined_records, results

    def record_unique_contributions(self, provider_counts: dict[str, int]) -> None:
        """Update how many deduplicated unique postings each provider contributed."""
        for name, count in provider_counts.items():
            snap = self._health.get(name)
            if snap is not None:
                snap.unique_records_contributed += count

    def get_health_report(self) -> list[dict[str, Any]]:
        """Return safe, non-secret status and telemetry for every provider."""
        # Refresh dynamic enabled/configured flags
        for name, adapter in self._adapters.items():
            snap = self._health[name]
            snap.enabled = adapter.enabled
            snap.configured = adapter.configured
        return [self._health[name].to_dict() for name in sorted(self._health.keys())]


_registry_singleton: ProviderRegistry | None = None


def get_provider_registry() -> ProviderRegistry:
    global _registry_singleton
    if _registry_singleton is None:
        _registry_singleton = ProviderRegistry()
    return _registry_singleton


def reset_provider_registry() -> None:
    global _registry_singleton
    _registry_singleton = None
