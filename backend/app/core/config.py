"""Centralized Pydantic Settings loaded strictly from `backend/.env`.

All API keys, tokens, secrets, and database credentials are validated here.
Provider adapters consume this settings object directly and never read
`os.environ` independently. Secret values are never logged or returned in API
responses.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve backend/.env regardless of the current working directory
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_ENV_FILE = _BACKEND_DIR / ".env"


class Settings(BaseSettings):
    """Centralized, validated runtime configuration."""

    model_config = SettingsConfigDict(
        env_file=str(_ENV_FILE),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- Application ---
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_name: str = "Talent Market Scout"
    debug: bool = True
    log_level: str = "INFO"
    secret_key: SecretStr = SecretStr("dev-only-change-in-production")
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # --- Persistence (application DB separated from LangGraph checkpoint state) ---
    database_url: str = "sqlite:///./talent_scout.db"
    checkpointer_backend: Literal["memory", "postgres"] = "memory"

    # --- Redis (optional caching/queue hook) ---
    redis_enabled: bool = False
    redis_url: str = "redis://localhost:6379/0"

    # --- LLM provider routing ---
    llm_provider: Literal["gemini", "openai", "anthropic", "mock"] = "gemini"
    gemini_api_key: str = ""
    openai_api_key: str = ""
    anthropic_api_key: str = ""

    default_llm_model: str = ""
    fast_llm_model: str = ""
    advanced_llm_model: str = ""

    gemini_fast_model: str = "gemini-3.8-flash"
    gemini_smart_model: str = "gemini-3.8-flash"
    openai_fast_model: str = "gpt-4o-mini"
    openai_smart_model: str = "gpt-4o"

    llm_temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    llm_timeout_seconds: int = Field(default=45, ge=5, le=300)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # --- Job Data Providers ---
    # 1. IndianAPI
    indianapi_enabled: bool = True
    indianapi_api_key: str = ""
    indianapi_base_url: str = "https://jobs.indianapi.in"

    # 2. Mantiks
    mantiks_enabled: bool = True
    mantiks_api_key: str = ""
    mantiks_base_url: str = "https://api.mantiks.io"

    # 3. Apify
    apify_enabled: bool = False
    apify_api_token: str = ""
    apify_base_url: str = "https://api.apify.com/v2"
    apify_actor_id: str = ""

    # 4. SerpApi (Google Jobs)
    serpapi_enabled: bool = True
    serpapi_api_key: str = ""
    serpapi_base_url: str = "https://serpapi.com"

    # 5. CoreSignal
    coresignal_enabled: bool = False
    coresignal_api_key: str = ""
    coresignal_base_url: str = "https://api.coresignal.com/cdapi"

    # 6. RapidAPI (generic configurable job API adapter)
    rapidapi_enabled: bool = False
    rapidapi_key: str = ""
    rapidapi_host: str = ""
    rapidapi_base_url: str = ""

    # 7. Arbeitnow (free public no-auth API)
    arbeitnow_enabled: bool = True
    arbeitnow_base_url: str = "https://www.arbeitnow.com"

    # 8. Adzuna (optional additional provider)
    adzuna_enabled: bool = False
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_base_url: str = "https://api.adzuna.com/v1/api/jobs"
    adzuna_default_country: str = "us"
    adzuna_timeout_seconds: float = Field(default=15.0, ge=1.0, le=120.0)
    adzuna_max_retries: int = Field(default=3, ge=0, le=5)
    adzuna_rate_limit_rps: float = Field(default=2.0, ge=0.1, le=20.0)
    adzuna_cache_ttl_seconds: int = Field(default=300, ge=0)

    use_mock_jobs: bool = False

    # --- Retrieval Configuration ---
    max_concurrent_providers: int = Field(default=3, ge=1, le=8)
    provider_timeout_seconds: float = Field(default=30.0, ge=1.0, le=180.0)
    max_provider_retries: int = Field(default=2, ge=0, le=5)
    max_search_expansions: int = Field(default=2, ge=0, le=2)
    max_postings_per_provider: int = Field(default=100, ge=1, le=500)
    analysis_batch_size: int = Field(default=50, ge=5, le=200)

    # --- Workflow Safeguards (backward-compatible aliases) ---
    min_postings_threshold: int = Field(default=15, ge=1)
    target_postings: int = Field(default=100, ge=5)
    max_search_retries: int = Field(default=2, ge=0, le=2)
    batch_size: int = Field(default=50, ge=5)
    parallel_batch_threshold: int = Field(default=200, ge=10)
    max_concurrency: int = Field(default=4, ge=1, le=16)

    # --- Cache ---
    cache_enabled: bool = True
    cache_ttl_seconds: int = Field(default=3600, ge=0)

    @field_validator(
        "indianapi_base_url",
        "mantiks_base_url",
        "apify_base_url",
        "serpapi_base_url",
        "coresignal_base_url",
        "rapidapi_base_url",
        "arbeitnow_base_url",
        "adzuna_base_url",
    )
    @classmethod
    def _validate_http_url(cls, value: str) -> str:
        cleaned = (value or "").strip().rstrip("/")
        if cleaned and not (cleaned.startswith("https://") or cleaned.startswith("http://")):
            raise ValueError(f"Provider base URL must start with http:// or https:// (got invalid value)")
        return cleaned

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def has_llm_credentials(self) -> bool:
        if self.llm_provider == "mock":
            return False
        if self.llm_provider == "gemini":
            return bool(self.gemini_api_key.strip())
        if self.llm_provider == "openai":
            return bool(self.openai_api_key.strip())
        if self.llm_provider == "anthropic":
            return bool(self.anthropic_api_key.strip())
        return False

    @property
    def has_adzuna_credentials(self) -> bool:
        return bool(self.adzuna_app_id.strip() and self.adzuna_app_key.strip())

    def provider_credential_status(self) -> dict[str, dict[str, object]]:
        """Return safe, non-secret availability status for every job provider."""
        return {
            "indianapi": {
                "enabled": self.indianapi_enabled,
                "configured": bool(self.indianapi_api_key.strip()),
                "auth_required": True,
                "regions": ["in"],
                "cost_tier": "paid/freemium",
            },
            "mantiks": {
                "enabled": self.mantiks_enabled,
                "configured": bool(self.mantiks_api_key.strip()),
                "auth_required": True,
                "regions": ["in", "global"],
                "cost_tier": "credit-based",
            },
            "apify": {
                "enabled": self.apify_enabled,
                "configured": bool(self.apify_api_token.strip() and self.apify_actor_id.strip()),
                "auth_required": True,
                "regions": ["global"],
                "cost_tier": "compute-credits",
            },
            "serpapi": {
                "enabled": self.serpapi_enabled,
                "configured": bool(self.serpapi_api_key.strip()),
                "auth_required": True,
                "regions": ["global", "us", "in", "gb", "ca", "au", "de", "fr", "nl", "sg"],
                "cost_tier": "paid/freemium",
            },
            "coresignal": {
                "enabled": self.coresignal_enabled,
                "configured": bool(self.coresignal_api_key.strip()),
                "auth_required": True,
                "regions": ["global"],
                "cost_tier": "enterprise-credits",
            },
            "rapidapi": {
                "enabled": self.rapidapi_enabled,
                "configured": bool(
                    self.rapidapi_key.strip()
                    and self.rapidapi_host.strip()
                    and self.rapidapi_base_url.strip()
                ),
                "auth_required": True,
                "regions": ["global"],
                "cost_tier": "marketplace-tiered",
            },
            "arbeitnow": {
                "enabled": self.arbeitnow_enabled,
                "configured": True,
                "auth_required": False,
                "regions": ["de", "eu", "gb", "remote"],
                "cost_tier": "free",
            },
            "adzuna": {
                "enabled": self.adzuna_enabled,
                "configured": self.has_adzuna_credentials,
                "auth_required": True,
                "regions": ["us", "gb", "in", "ca", "au", "de", "fr", "nl", "sg"],
                "cost_tier": "freemium",
            },
        }


@lru_cache
def get_settings() -> Settings:
    """Return cached centralized settings singleton."""
    return Settings()
