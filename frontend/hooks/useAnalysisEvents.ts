"use client";

import { useEffect, useState } from "react";
import { API_BASE } from "@/services/api";
import type { ExecutionEvent } from "@/services/types";

export function useAnalysisEvents(analysisId: string | null) {
  const [events, setEvents] = useState<ExecutionEvent[]>([]);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!analysisId) return;
    setEvents([]);

    const source = new EventSource(`${API_BASE}/api/analyses/${analysisId}/events`);
    source.onopen = () => setConnected(true);
    source.onerror = () => setConnected(false);

    const handleEvent = (e: MessageEvent) => {
      try {
        const parsed = JSON.parse(e.data) as ExecutionEvent;
        setEvents((prev) => {
          if (parsed.id && prev.some((x) => x.id === parsed.id)) return prev;
          return [...prev, parsed];
        });
      } catch {
        // Ignore malformed heartbeats
      }
    };

    source.addEventListener("stage_update", handleEvent);
    source.addEventListener("interrupt", handleEvent);
    source.addEventListener("completed", handleEvent);
    source.addEventListener("failed", handleEvent);

    return () => {
      source.close();
      setConnected(false);
    };
  }, [analysisId]);

  return { events, connected };
}
