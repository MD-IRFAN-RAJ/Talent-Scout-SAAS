"""In-process Server-Sent Events (SSE) event bus for real-time graph telemetry."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, AsyncGenerator


class EventBus:
    """Pub/sub event hub keyed by analysis_id.

    Keeps a short replay history per analysis so a client connecting slightly
    after graph start immediately receives every prior execution event.
    """

    def __init__(self, max_history: int = 200) -> None:
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)
        self._max_history = max_history

    def publish(self, analysis_id: str, event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Record and fan out an execution event synchronously."""
        payload = {
            "id": len(self._history[analysis_id]) + 1,
            "type": event_type,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        history = self._history[analysis_id]
        history.append(payload)
        if len(history) > self._max_history:
            del history[0 : len(history) - self._max_history]

        for queue in list(self._subscribers.get(analysis_id, [])):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass
        return payload

    def get_history(self, analysis_id: str) -> list[dict[str, Any]]:
        return list(self._history.get(analysis_id, []))

    async def subscribe(
        self, analysis_id: str, last_event_id: int = 0
    ) -> AsyncGenerator[dict[str, Any], None]:
        """Yield historical events after last_event_id, then live events."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers[analysis_id].append(queue)
        try:
            for item in self.get_history(analysis_id):
                if item["id"] > last_event_id:
                    yield {
                        "id": str(item["id"]),
                        "event": item["type"],
                        "data": json.dumps(item),
                    }

            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                    yield {
                        "id": str(item["id"]),
                        "event": item["type"],
                        "data": json.dumps(item),
                    }
                    if item["type"] in ("completed", "failed"):
                        break
                except asyncio.TimeoutError:
                    yield {
                        "event": "heartbeat",
                        "data": json.dumps(
                            {
                                "type": "heartbeat",
                                "timestamp": datetime.now(timezone.utc).isoformat(),
                            }
                        ),
                    }
        finally:
            subs = self._subscribers.get(analysis_id, [])
            if queue in subs:
                subs.remove(queue)


event_bus = EventBus()
