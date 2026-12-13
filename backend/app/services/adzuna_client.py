"""Resilient Adzuna Jobs API client with rate limiting, retries, and TTL caching."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Supported Adzuna country codes mapped from common location terms
COUNTRY_HINTS: dict[str, str] = {
    "india": "in",
    "bangalore": "in",
    "bengaluru": "in",
    "hyderabad": "in",
    "mumbai": "in",
    "delhi": "in",
    "pune": "in",
    "chennai": "in",
    "noida": "in",
    "gurgaon": "in",
    "gurugram": "in",
    "uk": "gb",
    "united kingdom": "gb",
    "london": "gb",
    "manchester": "gb",
    "canada": "ca",
    "toronto": "ca",
    "vancouver": "ca",
    "montreal": "ca",
    "australia": "au",
    "sydney": "au",
    "melbourne": "au",
    "germany": "de",
    "berlin": "de",
    "munich": "de",
    "france": "fr",
    "paris": "fr",
    "netherlands": "nl",
    "amsterdam": "nl",
    "singapore": "sg",
    "usa": "us",
    "united states": "us",
    "texas": "us",
    "austin": "us",
    "dallas": "us",
    "houston": "us",
    "california": "us",
    "san francisco": "us",
    "new york": "us",
    "nyc": "us",
    "seattle": "us",
    "chicago": "us",
    "boston": "us",
}

CURRENCY_BY_COUNTRY: dict[str, str] = {
    "us": "USD",
    "in": "INR",
    "gb": "GBP",
    "ca": "CAD",
    "au": "AUD",
    "de": "EUR",
    "fr": "EUR",
    "nl": "EUR",
    "sg": "SGD",
}


def infer_country_code(location: str, default: str = "us") -> str:
    """Infer Adzuna 2-letter country code from a free-text location."""
    loc_lower = location.lower()
    for token, code in COUNTRY_HINTS.items():
        if token in loc_lower:
            return code
    return default


class _SimpleRateLimiter:
    """Thread-safe minimum-interval rate limiter."""

    def __init__(self, rps: float) -> None:
        self._min_interval = 1.0 / max(rps, 0.1)
        self._lock = threading.Lock()
        self._last_ts = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            elapsed = now - self._last_ts
            if elapsed < self._min_interval:
                time.sleep(self._min_interval - elapsed)
            self._last_ts = time.monotonic()


class _TTLCache:
    """Lightweight in-memory TTL cache for Adzuna search responses."""

    def __init__(self, ttl_seconds: int = 300) -> None:
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._store: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    def get(self, key: str) -> list[dict[str, Any]] | None:
        with self._lock:
            entry = self._store.get(key)
            if not entry:
                return None
            expires_at, data = entry
            if time.monotonic() > expires_at:
                del self._store[key]
                return None
            return data

    def set(self, key: str, value: list[dict[str, Any]]) -> None:
        with self._lock:
            self._store[key] = (time.monotonic() + self._ttl, value)


class AdzunaClientError(RuntimeError):
    """Raised when the Adzuna API fails after bounded retries."""


class AdzunaClient:
    """HTTP client for Adzuna Jobs API v1."""

    BASE_URL = "https://api.adzuna.com/v1/api/jobs"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._rate_limiter = _SimpleRateLimiter(self.settings.adzuna_rate_limit_rps)
        self._cache = _TTLCache(self.settings.adzuna_cache_ttl_seconds)

    def _cache_key(
        self, country: str, what: str, where: str, page: int, results_per_page: int, max_days_old: int
    ) -> str:
        raw = json.dumps(
            {
                "country": country,
                "what": what.lower().strip(),
                "where": where.lower().strip(),
                "page": page,
                "rpp": results_per_page,
                "days": max_days_old,
            },
            sort_keys=True,
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def search_jobs(
        self,
        what: str,
        where: str,
        country: str | None = None,
        page: int = 1,
        results_per_page: int = 50,
        max_days_old: int = 30,
    ) -> list[dict[str, Any]]:
        """Fetch a single page of jobs from Adzuna with retries and backoff."""
        if not self.settings.has_adzuna_credentials:
            raise AdzunaClientError("Adzuna API credentials (ADZUNA_APP_ID / ADZUNA_APP_KEY) are not configured.")

        cc = (country or infer_country_code(where, self.settings.adzuna_default_country)).lower()
        rpp = min(max(results_per_page, 1), 50)
        key = self._cache_key(cc, what, where, page, rpp, max_days_old)
        cached = self._cache.get(key)
        if cached is not None:
            logger.debug("Adzuna cache hit for what=%r where=%r page=%d", what, where, page)
            return cached

        url = f"{self.BASE_URL}/{cc}/search/{page}"
        params = {
            "app_id": self.settings.adzuna_app_id,
            "app_key": self.settings.adzuna_app_key,
            "what": what,
            "where": where,
            "results_per_page": rpp,
            "max_days_old": max_days_old,
            "content-type": "application/json",
        }

        last_err: Exception | None = None
        max_attempts = max(1, self.settings.adzuna_max_retries)
        for attempt in range(1, max_attempts + 1):
            self._rate_limiter.wait()
            try:
                with httpx.Client(timeout=self.settings.adzuna_timeout_seconds) as client:
                    response = client.get(url, params=params)
                if response.status_code == 429:
                    backoff = min(8.0, 1.5 ** attempt)
                    logger.warning("Adzuna 429 rate limit hit (attempt %d/%d); sleeping %.1fs", attempt, max_attempts, backoff)
                    time.sleep(backoff)
                    last_err = AdzunaClientError("Adzuna rate limit exceeded (HTTP 429)")
                    continue
                if response.status_code >= 500:
                    backoff = min(6.0, 1.2 ** attempt)
                    logger.warning("Adzuna %d server error (attempt %d/%d)", response.status_code, attempt, max_attempts)
                    time.sleep(backoff)
                    last_err = AdzunaClientError(f"Adzuna server error (HTTP {response.status_code})")
                    continue
                response.raise_for_status()
                payload = response.json()
                results = payload.get("results", [])
                if not isinstance(results, list):
                    raise AdzunaClientError("Unexpected Adzuna response shape: 'results' is not a list")

                currency = CURRENCY_BY_COUNTRY.get(cc, "USD")
                for row in results:
                    row.setdefault("_source", "adzuna")
                    row.setdefault("_currency", currency)
                    row.setdefault("_country", cc)

                self._cache.set(key, results)
                return results
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_err = exc
                backoff = min(6.0, 1.3 ** attempt)
                logger.warning("Adzuna network/timeout error (attempt %d/%d): %s", attempt, max_attempts, exc)
                time.sleep(backoff)
            except httpx.HTTPStatusError as exc:
                raise AdzunaClientError(f"Adzuna HTTP {exc.response.status_code}: {exc.response.text[:200]}") from exc
            except Exception as exc:
                last_err = exc
                break

        raise AdzunaClientError(f"Adzuna request failed after {max_attempts} attempts: {last_err}")


_default_client: AdzunaClient | None = None


def get_adzuna_client() -> AdzunaClient:
    global _default_client
    if _default_client is None:
        _default_client = AdzunaClient()
    return _default_client
