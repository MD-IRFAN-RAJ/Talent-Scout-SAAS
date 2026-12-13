"""Shared provider adapter interface, error taxonomy, and health monitoring."""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx

from app.core.config import Settings
from app.core.logging import get_logger

logger = get_logger(__name__)


# --- Typed error hierarchy (never exposes API keys in messages) ---


class ProviderError(RuntimeError):
    """Base error for job provider failures."""

    def __init__(self, provider: str, message: str, status_code: int | None = None) -> None:
        super().__init__(f"[{provider}] {message}")
        self.provider = provider
        self.message = message
        self.status_code = status_code


class ProviderConfigError(ProviderError):
    """Raised when a provider is missing required credentials or URL config."""


class ProviderAuthError(ProviderError):
    """Raised on HTTP 401/403 invalid or unauthorized credentials."""


class ProviderRateLimitError(ProviderError):
    """Raised on HTTP 429 rate limiting after retries."""


class ProviderTimeoutError(ProviderError):
    """Raised when a provider request times out."""


class ProviderResponseError(ProviderError):
    """Raised when a provider returns malformed or unexpected payloads."""


@dataclass
class ProviderSearchQuery:
    """Normalized query passed to every job-data provider adapter."""

    job_title: str
    location: str
    country_code: str = "us"
    max_days_old: int = 30
    limit: int = 50
    page: int = 1
    keywords: list[str] = field(default_factory=list)


@dataclass
class ProviderResult:
    """Normalized outcome of a single provider search call."""

    provider: str
    records: list[dict[str, Any]] = field(default_factory=list)
    latency_ms: float = 0.0
    credits_consumed: int = 0
    error: str | None = None
    rate_limited: bool = False
    has_more: bool = False


@dataclass
class ProviderHealthSnapshot:
    """Runtime telemetry tracked per provider (safe for API exposure)."""

    name: str
    enabled: bool = False
    configured: bool = False
    auth_required: bool = True
    cost_tier: str = "unknown"
    supported_regions: list[str] = field(default_factory=list)
    successful_requests: int = 0
    failed_requests: int = 0
    rate_limit_hits: int = 0
    total_latency_ms: float = 0.0
    credits_consumed: int = 0
    records_returned: int = 0
    unique_records_contributed: int = 0
    last_successful_at: str | None = None
    last_error: str | None = None

    @property
    def avg_latency_ms(self) -> float:
        total = self.successful_requests + self.failed_requests
        return round(self.total_latency_ms / total, 1) if total > 0 else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "configured": self.configured,
            "auth_required": self.auth_required,
            "cost_tier": self.cost_tier,
            "supported_regions": self.supported_regions,
            "successful_requests": self.successful_requests,
            "failed_requests": self.failed_requests,
            "rate_limit_hits": self.rate_limit_hits,
            "avg_latency_ms": self.avg_latency_ms,
            "credits_consumed": self.credits_consumed,
            "records_returned": self.records_returned,
            "unique_records_contributed": self.unique_records_contributed,
            "last_successful_at": self.last_successful_at,
            "last_error": self.last_error,
        }


class JobProviderAdapter(ABC):
    """Abstract base class implemented independently by every job API adapter."""

    name: str = "base"
    auth_required: bool = True
    supported_regions: list[str] = ["global"]
    cost_tier: str = "freemium"
    priority: int = 50  # Lower = preferred first when selecting sources

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    @property
    @abstractmethod
    def enabled(self) -> bool:
        """Whether this provider is enabled in centralized settings."""

    @property
    @abstractmethod
    def configured(self) -> bool:
        """Whether required credentials/config are present."""

    def supports_region(self, country_code: str) -> bool:
        cc = (country_code or "").lower()
        return "global" in self.supported_regions or cc in self.supported_regions

    @abstractmethod
    async def fetch_jobs(self, query: ProviderSearchQuery) -> list[dict[str, Any]]:
        """Execute an authenticated, paginated job search and return raw normalized dicts.

        Each returned dict MUST preserve `_source`, `_retrieved_at`, and `_provider_meta`
        and map into the fields expected by `services.data_cleaning.clean_and_dedupe_postings`.
        """

    def _base_record(
        self,
        *,
        source_id: str,
        title: str,
        company: str,
        location: str,
        description: str,
        url: str,
        posted_at: str | None = None,
        salary_min: float | None = None,
        salary_max: float | None = None,
        currency: str = "USD",
        is_remote: bool = False,
        skills: list[str] | None = None,
        provider_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Standardized intermediate record ready for cross-provider deduplication."""
        return {
            "id": f"{self.name}:{source_id}",
            "title": (title or "").strip(),
            "company": {"display_name": (company or "Unknown Employer").strip()},
            "location": {"display_name": (location or "").strip()},
            "description": (description or "").strip(),
            "redirect_url": (url or "").strip(),
            "created": posted_at,
            "salary_min": salary_min,
            "salary_max": salary_max,
            "salary_is_predicted": "0",
            "_source": self.name,
            "_currency": (currency or "USD").upper(),
            "_retrieved_at": datetime.now(timezone.utc).isoformat(),
            "_skills_hint": list(skills or []),
            "_is_remote_hint": is_remote,
            "_provider_meta": provider_meta or {},
        }

    async def search(self, query: ProviderSearchQuery) -> ProviderResult:
        """Execute search with config validation, bounded retries, and latency tracking."""
        if not self.enabled:
            return ProviderResult(provider=self.name, error="Provider is disabled")
        if not self.configured:
            return ProviderResult(provider=self.name, error="Missing required credentials or base URL")

        max_attempts = max(1, 1 + self.settings.max_provider_retries)
        start = time.monotonic()
        last_error: Exception | None = None
        rate_limited = False

        for attempt in range(1, max_attempts + 1):
            try:
                records = await self.fetch_jobs(query)
                latency = (time.monotonic() - start) * 1000.0
                return ProviderResult(
                    provider=self.name,
                    records=records,
                    latency_ms=round(latency, 1),
                    credits_consumed=1 if self.auth_required else 0,
                )
            except (ProviderAuthError, ProviderConfigError) as exc:
                # Never retry invalid credentials or missing config
                latency = (time.monotonic() - start) * 1000.0
                return ProviderResult(provider=self.name, latency_ms=round(latency, 1), error=exc.message)
            except ProviderResponseError as exc:
                # Fail fast on 4xx client errors (400/404) so other healthy providers finish quickly
                if exc.status_code is not None and 400 <= exc.status_code < 500:
                    latency = (time.monotonic() - start) * 1000.0
                    return ProviderResult(provider=self.name, latency_ms=round(latency, 1), error=exc.message)
                last_error = exc
                if attempt < max_attempts:
                    await asyncio.sleep(min(3.0, 0.5 * attempt))
            except ProviderRateLimitError as exc:
                rate_limited = True
                last_error = exc
                if attempt < max_attempts:
                    await asyncio.sleep(min(4.0, 0.8 * (2 ** (attempt - 1))))
            except (ProviderTimeoutError, httpx.TimeoutException, httpx.NetworkError) as exc:
                last_error = exc
                if attempt < max_attempts:
                    await asyncio.sleep(min(3.0, 0.5 * attempt))
            except Exception as exc:
                last_error = exc
                break

        latency = (time.monotonic() - start) * 1000.0
        logger.warning("Provider %s failed after %d attempt(s): %s", self.name, max_attempts, last_error)
        return ProviderResult(
            provider=self.name,
            latency_ms=round(latency, 1),
            error=str(last_error) if last_error else "Unknown provider error",
            rate_limited=rate_limited,
        )

    def _raise_for_status(self, response: httpx.Response) -> None:
        """Map HTTP errors consistently across all adapters without leaking secrets."""
        code = response.status_code
        if code in (401, 403):
            raise ProviderAuthError(self.name, f"Authentication failed (HTTP {code})", status_code=code)
        if code == 429:
            raise ProviderRateLimitError(self.name, "Rate limit exceeded (HTTP 429)", status_code=code)
        if code >= 500:
            raise ProviderResponseError(self.name, f"Upstream server error (HTTP {code})", status_code=code)
        if code >= 400:
            raise ProviderResponseError(self.name, f"Client error (HTTP {code})", status_code=code)
