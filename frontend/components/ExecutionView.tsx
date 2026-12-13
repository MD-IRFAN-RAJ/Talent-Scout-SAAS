"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Loader2,
  PauseCircle,
  Play,
  Radio,
} from "lucide-react";
import type { AnalysisStatusResponse, ExecutionEvent, SearchPlan } from "@/services/types";

interface Props {
  status: AnalysisStatusResponse;
  events: ExecutionEvent[];
  sseConnected: boolean;
  resuming: boolean;
  onSubmitClarification: (answers: Record<string, string>) => Promise<void>;
  onApprovePlan: (plan: SearchPlan) => Promise<void>;
}

const WORKERS = [
  { key: "intake", label: "Intake" },
  { key: "clarification", label: "Clarification" },
  { key: "search_planner", label: "Search Planner" },
  { key: "retrieval", label: "Retrieval Tool" },
  { key: "data_cleaning", label: "Data Cleaning" },
  { key: "skills", label: "Skills Worker" },
  { key: "salary", label: "Salary Worker" },
  { key: "demand", label: "Demand Worker" },
  { key: "quality", label: "Quality Worker" },
  { key: "report", label: "Report Builder" },
];

export function ExecutionView({
  status,
  events,
  sseConnected,
  resuming,
  onSubmitClarification,
  onApprovePlan,
}: Props) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [editablePlan, setEditablePlan] = useState<SearchPlan | null>(null);
  const [variantsText, setVariantsText] = useState("");

  useEffect(() => {
    const intr = status.pending_interrupt;
    if (intr?.type === "search_plan_approval" && intr.search_plan) {
      setEditablePlan(intr.search_plan);
      setVariantsText(intr.search_plan.title_variants.join(", "));
    }
  }, [status.pending_interrupt]);

  const handleClarifySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await onSubmitClarification(answers);
  };

  const handleApproveSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editablePlan) return;
    const cleanedVariants = variantsText
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    await onApprovePlan({
      ...editablePlan,
      title_variants: cleanedVariants.length > 0 ? cleanedVariants : editablePlan.title_variants,
    });
  };

  const intr = status.pending_interrupt;

  return (
    <div className="space-y-6">
      {/* Top Status Banner */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div>
          <div className="flex items-center gap-2.5">
            {status.status === "awaiting_input" ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-100 px-3 py-1 text-xs font-semibold text-amber-800">
                <PauseCircle className="h-3.5 w-3.5" />
                Human Input Required
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-100 px-3 py-1 text-xs font-semibold text-brand-700">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                Executing
              </span>
            )}
            <span className="inline-flex items-center gap-1 text-xs text-slate-500">
              <Radio className={`h-3 w-3 ${sseConnected ? "text-emerald-500" : "text-slate-400"}`} />
              {sseConnected ? "Live SSE connected" : "Event stream synced"}
            </span>
          </div>
          <h2 className="mt-2 text-2xl font-bold text-navy-900">
            {status.role} — {status.location}
          </h2>
          <p className="text-xs text-slate-500">
            Thread: <code>{status.thread_id}</code> · Stage: <strong>{status.current_stage}</strong>
          </p>
        </div>

        <div className="flex gap-6 text-center">
          <div>
            <div className="text-2xl font-bold text-navy-900">{status.total_postings}</div>
            <div className="text-xs text-slate-500">Unique Postings</div>
          </div>
          <div>
            <div className="text-2xl font-bold text-navy-900">{status.search_attempts}</div>
            <div className="text-xs text-slate-500">Search Attempts</div>
          </div>
        </div>
      </div>

      {/* Interactive HITL Pause Panels */}
      {intr?.type === "clarification" && intr.questions && (
        <form
          onSubmit={handleClarifySubmit}
          className="rounded-2xl border-2 border-amber-300 bg-amber-50/70 p-6 shadow-sm space-y-5"
        >
          <div>
            <h3 className="text-lg font-semibold text-navy-900">
              Clarification Needed Before Searching
            </h3>
            <p className="mt-1 text-sm text-slate-700">
              {intr.reason || "Please clarify these details so we gather accurate market data."}
            </p>
          </div>
          <div className="space-y-4">
            {intr.questions.map((q) => (
              <div key={q.id} className="rounded-xl border border-amber-200 bg-white p-4">
                <label className="block text-sm font-medium text-navy-900">{q.question}</label>
                <p className="mt-0.5 text-xs text-slate-500">{q.reason}</p>
                {q.options && q.options.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-2">
                    {q.options.map((opt) => (
                      <button
                        key={opt}
                        type="button"
                        onClick={() => setAnswers((prev) => ({ ...prev, [q.id]: opt }))}
                        className={`rounded-full px-3 py-1 text-xs font-medium border transition ${
                          answers[q.id] === opt
                            ? "border-brand-600 bg-brand-600 text-white"
                            : "border-slate-200 bg-slate-50 text-slate-700 hover:border-brand-400"
                        }`}
                      >
                        {opt}
                      </button>
                    ))}
                  </div>
                )}
                <input
                  value={answers[q.id] || ""}
                  onChange={(e) => setAnswers((prev) => ({ ...prev, [q.id]: e.target.value }))}
                  placeholder="Type your answer or select an option above..."
                  className="mt-3 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                />
              </div>
            ))}
          </div>
          <button
            type="submit"
            disabled={resuming}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Play className="h-4 w-4" />
            {resuming ? "Resuming Graph..." : "Submit Answers & Resume"}
          </button>
        </form>
      )}

      {intr?.type === "search_plan_approval" && editablePlan && (
        <form
          onSubmit={handleApproveSubmit}
          className="rounded-2xl border-2 border-brand-200 bg-brand-50/40 p-6 shadow-sm space-y-5"
        >
          <div>
            <h3 className="text-lg font-semibold text-navy-900">
              Approve or Edit Search Plan
            </h3>
            <p className="mt-1 text-sm text-slate-600">{editablePlan.rationale}</p>
          </div>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Title Variants (comma-separated)
              </label>
              <input
                value={variantsText}
                onChange={(e) => setVariantsText(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                Location
              </label>
              <input
                value={editablePlan.location}
                onChange={(e) =>
                  setEditablePlan((p) => (p ? { ...p, location: e.target.value } : p))
                }
                className="w-full rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm focus:border-brand-500 focus:outline-none"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Date Range (days)
                </label>
                <input
                  type="number"
                  min={7}
                  max={180}
                  value={editablePlan.date_range_days}
                  onChange={(e) =>
                    setEditablePlan((p) =>
                      p ? { ...p, date_range_days: Number(e.target.value) } : p
                    )
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Target Postings
                </label>
                <input
                  type="number"
                  min={10}
                  max={500}
                  value={editablePlan.target_postings}
                  onChange={(e) =>
                    setEditablePlan((p) =>
                      p ? { ...p, target_postings: Number(e.target.value) } : p
                    )
                  }
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                />
              </div>
            </div>
          </div>
          <button
            type="submit"
            disabled={resuming}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-brand-700 disabled:opacity-60"
          >
            <Play className="h-4 w-4" />
            {resuming ? "Fetching & Analyzing..." : "Approve Plan & Run Analysis"}
          </button>
        </form>
      )}

      {/* Warnings / Errors */}
      {(status.errors.length > 0 || status.warnings.length > 0) && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 space-y-1.5">
          {status.errors.map((e, i) => (
            <div key={i} className="flex items-start gap-2 text-xs text-red-700 font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{e}</span>
            </div>
          ))}
          {status.warnings.map((w, i) => (
            <div key={i} className="flex items-start gap-2 text-xs text-amber-800">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{w}</span>
            </div>
          ))}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        {/* Worker Status Grid */}
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-semibold text-navy-900">Worker Status</h3>
          <div className="space-y-2.5">
            {WORKERS.map((w) => {
              const st = status.worker_statuses[w.key] || "pending";
              return (
                <div
                  key={w.key}
                  className="flex items-center justify-between rounded-lg bg-slate-50 px-3 py-2 text-xs"
                >
                  <span className="font-medium text-slate-700">{w.label}</span>
                  <span className="inline-flex items-center gap-1 capitalize text-slate-600">
                    {st === "completed" && <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />}
                    {st === "waiting_human" && <PauseCircle className="h-3.5 w-3.5 text-amber-500" />}
                    {st === "running" && <Loader2 className="h-3.5 w-3.5 animate-spin text-brand-600" />}
                    {st === "pending" && <Clock className="h-3.5 w-3.5 text-slate-300" />}
                    {st.replace("_", " ")}
                  </span>
                </div>
              );
            })}
          </div>
        </div>

        {/* Live SSE Event Log */}
        <div className="lg:col-span-2 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-semibold text-navy-900">
            Execution Event Stream ({events.length})
          </h3>
          {events.length === 0 ? (
            <p className="text-xs text-slate-500">Waiting for backend events...</p>
          ) : (
            <div className="max-h-96 space-y-2 overflow-y-auto pr-1">
              {events.map((ev) => (
                <div
                  key={ev.id}
                  className="flex items-start gap-3 rounded-lg border border-slate-100 bg-slate-50 px-3.5 py-2.5 text-xs"
                >
                  <span className="mt-0.5 shrink-0 rounded bg-brand-100 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-brand-700">
                    {ev.type}
                  </span>
                  <div className="flex-1">
                    <div className="text-navy-900">{ev.data.message || ev.data.stage}</div>
                    <div className="mt-0.5 text-[10px] text-slate-400">
                      {new Date(ev.timestamp).toLocaleTimeString()}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
