"""Configurable LLM provider factory with fast/smart model routing and safe retries."""

from __future__ import annotations

from typing import Literal, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

ModelTier = Literal["fast", "smart"]
T = TypeVar("T", bound=BaseModel)


def get_chat_model(tier: ModelTier = "fast", settings: Settings | None = None) -> BaseChatModel | None:
    """Return a configured chat model for the requested cost/capability tier.

    Returns ``None`` when no API key is configured or ``LLM_PROVIDER=mock``,
    allowing callers to use deterministic local fallbacks without crashing.
    """
    cfg = settings or get_settings()

    if not cfg.has_llm_credentials:
        return None

    try:
        if cfg.llm_provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            model_name = (
                (cfg.fast_llm_model or cfg.gemini_fast_model)
                if tier == "fast"
                else (cfg.advanced_llm_model or cfg.gemini_smart_model)
            )
            return ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=cfg.gemini_api_key,
                temperature=cfg.llm_temperature,
                timeout=cfg.llm_timeout_seconds,
                max_retries=cfg.llm_max_retries,
            )

        if cfg.llm_provider == "openai":
            from langchain_openai import ChatOpenAI

            model_name = cfg.openai_fast_model if tier == "fast" else cfg.openai_smart_model
            return ChatOpenAI(
                model=model_name,
                api_key=cfg.openai_api_key,
                temperature=cfg.llm_temperature,
                timeout=cfg.llm_timeout_seconds,
                max_retries=cfg.llm_max_retries,
            )
    except Exception as exc:  # pragma: no cover - defensive runtime guard
        logger.warning("Failed to initialize %s LLM (%s): %s", cfg.llm_provider, tier, exc)
        return None

    return None


def invoke_structured_with_fallback(
    schema: type[T],
    system_prompt: str,
    user_prompt: str,
    tier: ModelTier = "fast",
    fallback_tier: ModelTier | None = "smart",
    settings: Settings | None = None,
) -> T | None:
    """Call an LLM with Pydantic structured output, retrying once on a fallback tier.

    Returns ``None`` if no LLM credentials exist or if every attempt fails or
    returns malformed output, so deterministic Python logic can take over safely.
    """
    cfg = settings or get_settings()
    tiers_to_try: list[ModelTier] = [tier]
    if fallback_tier and fallback_tier != tier:
        tiers_to_try.append(fallback_tier)

    for current_tier in tiers_to_try:
        model = get_chat_model(tier=current_tier, settings=cfg)
        if model is None:
            return None
        try:
            structured_llm = model.with_structured_output(schema)
            result = structured_llm.invoke(
                [
                    ("system", system_prompt),
                    ("human", user_prompt),
                ]
            )
            if isinstance(result, schema):
                return result
            return schema.model_validate(result)
        except Exception as exc:
            logger.warning(
                "Structured LLM call failed for %s (tier=%s): %s",
                schema.__name__,
                current_tier,
                exc,
            )
            continue

    return None
