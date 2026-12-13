"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, Database, RefreshCw, XCircle, MinusCircle } from "lucide-react";
import { getProviders } from "@/services/api";
import type { ProviderStatus } from "@/services/types";

export function DataSourcesPanel() {
  const [providers, setProviders] = useState<ProviderStatus[]>([]);
  const [open, setOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getProviders();
      setProviders(data.providers);
    } catch {
      setError("Backend offline — start FastAPI server to inspect live provider health.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open && providers.length === 0) {
      load();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  const readyCount = providers.filter((p) => p.enabled && p.configured).length;

  return (
    <div className="mx-auto max-w-3xl rounded-2xl border border-slate-200 bg-white shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between px-6 py-4 text-left"
      >
        <div className="flex items-center gap-2.5">
          <Database className="h-4 w-4 text-brand-600" />
          <span className="text-sm font-semibold text-navy-900">
            Data Sources & Provider Health
          </span>
          {providers.length > 0 && (
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-[11px] font-medium text-slate-600">
              {readyCount} / {providers.length} ready
            </span>
          )}
        </div>
        {open ? (
          <ChevronUp className="h-4 w-4 text-slate-400" />
        ) : (
          <ChevronDown className="h-4 w-4 text-slate-400" />
        )}
      </button>

      {open && (
        <div className="border-t border-slate-100 px-6 py-4 space-y-3">
          <div className="flex items-center justify-between">
            <p className="text-xs text-slate-500">
              Credentials are managed strictly in <code>backend/.env</code>. Never exposed to the browser.
            </p>
            <button
              type="button"
              onClick={load}
              disabled={loading}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50"
            >
              <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>

          {error && <p className="text-xs text-amber-700">{error}</p>}

          {providers.length > 0 && (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-100 text-[10px] uppercase tracking-wide text-slate-500">
                    <th className="py-2 pr-3">Provider</th>
                    <th className="py-2 pr-3">Status</th>
                    <th className="py-2 pr-3">Regions</th>
                    <th className="py-2 pr-3">Cost Tier</th>
                    <th className="py-2 pr-3 text-right">Records</th>
                    <th className="py-2 text-right">Latency</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {providers.map((p) => {
                    const ready = p.enabled && p.configured;
                    return (
                      <tr key={p.name}>
                        <td className="py-2.5 pr-3 font-medium capitalize text-navy-900">
                          {p.name}
                        </td>
                        <td className="py-2.5 pr-3">
                          {!p.enabled ? (
                            <span className="inline-flex items-center gap-1 text-slate-400">
                              <MinusCircle className="h-3.5 w-3.5" /> Disabled
                            </span>
                          ) : ready ? (
                            <span className="inline-flex items-center gap-1 text-emerald-700">
                              <CheckCircle2 className="h-3.5 w-3.5" /> Ready
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 text-amber-700">
                              <XCircle className="h-3.5 w-3.5" /> Missing Key
                            </span>
                          )}
                        </td>
                        <td className="py-2.5 pr-3 text-slate-600">
                          {p.supported_regions.slice(0, 4).join(", ")}
                        </td>
                        <td className="py-2.5 pr-3 text-slate-500">{p.cost_tier}</td>
                        <td className="py-2.5 pr-3 text-right tabular-nums text-slate-700">
                          {p.records_returned} ({p.unique_records_contributed} unique)
                        </td>
                        <td className="py-2.5 text-right tabular-nums text-slate-500">
                          {p.avg_latency_ms > 0 ? `${p.avg_latency_ms} ms` : "—"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
