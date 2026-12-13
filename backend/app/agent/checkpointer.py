"""LangGraph checkpointer and Store factory.

Uses MemorySaver and InMemoryStore by default for zero-setup local runs,
structured so PostgreSQL-backed checkpointing can be swapped in via
CHECKPOINTER_BACKEND=postgres without changing graph code.
"""

from __future__ import annotations

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.store.memory import InMemoryStore

from app.core.config import Settings, get_settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_checkpointer: BaseCheckpointSaver | None = None
_store: InMemoryStore | None = None


def get_checkpointer(settings: Settings | None = None) -> BaseCheckpointSaver:
    """Return singleton LangGraph checkpointer."""
    global _checkpointer
    if _checkpointer is not None:
        return _checkpointer

    cfg = settings or get_settings()
    if cfg.checkpointer_backend == "postgres":
        try:
            # Future-ready hook: install `langgraph-checkpoint-postgres` to enable
            from langgraph.checkpoint.postgres import PostgresSaver  # type: ignore[import-not-found]

            logger.info("Initializing PostgresSaver checkpointer")
            _checkpointer = PostgresSaver.from_conn_string(cfg.database_url)
            return _checkpointer
        except Exception as exc:
            logger.warning(
                "PostgresSaver unavailable (%s); falling back to MemorySaver.", exc
            )

    _checkpointer = MemorySaver()
    return _checkpointer


def get_preference_store() -> InMemoryStore:
    """Return LangGraph long-term Store remembering user preferences (e.g., currency)."""
    global _store
    if _store is None:
        _store = InMemoryStore()
    return _store


def reset_checkpointer() -> None:
    """Helper used in tests to start with a clean checkpoint state."""
    global _checkpointer, _store
    _checkpointer = None
    _store = None
