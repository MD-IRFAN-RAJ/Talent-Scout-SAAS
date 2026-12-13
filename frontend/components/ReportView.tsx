"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Download, ExternalLink, RotateCcw, ShieldCheck, AlertCircle } from "lucide-react";
import type { AnalysisReportResponse, ConfidenceLevel, HiringOutlook } from "@/services/types";

interface Props {
  report: AnalysisReportResponse;
  onStartNew: () => void;
}

const OUTLOOK_STYLES: Record<HiringOutlook, string> = {
  Favourable: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  Competitive: "bg-amber-50 text-amber-800 ring-amber-200",
  "Hard to fill": "bg-rose-50 text-rose-700 ring-rose-200",
};

const CONF_STYLES: Record<ConfidenceLevel, string> = {
  High: "bg-emerald-100 text-emerald-800",
  Medium: "bg-amber-100 text-amber-800",
  Low: "bg-slate-200 text-slate-700",
};

function formatCurrency(val: number | null, currency: string) {
  if (val === null || val === undefined) return "N/A";
  try {
    return new Intl.NumberFormat("en-US", {
      style: "currency",
      currency,
      maximumFractionDigits: 0,
    }).format(val);
  } catch {
    return `${currency} ${Math.round(val).toLocaleString()}`;
  }
}

function downloadFile(filename: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function ReportView({ report, onStartNew }: Props) {
  const { brief, markdown_report } = report;
  const comp = brief.compensation;

  const skillData = brief.skills.top_skills.slice(0, 10).map((s) => ({
    name: s.name,
    percentage: s.percentage,
    count: s.count,
  }));

  const employerData = brief.demand.top_employers.slice(0, 8).map((e) => ({
    company: e.company.length > 18 ? e.company.slice(0, 17) + "…" : e.company,
    fullCompany: e.company,
    count: e.posting_count,
  }));

  const salaryDistData =
    comp.min_salary !== null
      ? [
          { label: "Min", value: comp.min_salary },
          { label: "P25", value: comp.p25_salary ?? 0 },
          { label: "Median", value: comp.median_salary ?? 0 },
          { label: "P75", value: comp.p75_salary ?? 0 },
          { label: "Max", value: comp.max_salary ?? 0 },
        ]
      : [];

  return (
    <div className="space-y-6">
      {/* Header & Exports */}
      <div className="flex flex-wrap items-start justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="space-y-2 max-w-3xl">
          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 ring-inset ${
                OUTLOOK_STYLES[brief.hiring_outlook]
              }`}
            >
              Outlook: {brief.hiring_outlook}
            </span>
            <span
              className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-semibold ${
                CONF_STYLES[brief.overall_confidence]
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {brief.overall_confidence} Confidence
            </span>
            {brief.run_notes.data_source === "mock_fixture" && (
              <span className="inline-flex items-center gap-1 rounded-full bg-purple-100 px-2.5 py-1 text-xs font-semibold text-purple-800">
                <AlertCircle className="h-3.5 w-3.5" />
                Mock Fixture Data
              </span>
            )}
          </div>
          <h2 className="text-2xl font-bold text-navy-900">
            {brief.role} — {brief.location}
          </h2>
          <p className="text-sm text-slate-600">{brief.outlook_reason}</p>
        </div>

        <div className="flex flex-wrap gap-2">
          <button
            onClick={() =>
              downloadFile(
                `talent-brief-${brief.analysis_id.slice(0, 8)}.json`,
                JSON.stringify(brief, null, 2),
                "application/json"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" /> Export JSON
          </button>
          <button
            onClick={() =>
              downloadFile(
                `talent-brief-${brief.analysis_id.slice(0, 8)}.md`,
                markdown_report,
                "text/markdown"
              )
            }
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-brand-700"
          >
            <Download className="h-3.5 w-3.5" /> Export Markdown
          </button>
          <button
            onClick={onStartNew}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-slate-50 px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100"
          >
            <RotateCcw className="h-3.5 w-3.5" /> New Analysis
          </button>
        </div>
      </div>

      {/* Executive Summary */}
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-brand-600">
          Executive Summary
        </h3>
        <p className="mt-2 text-sm leading-relaxed text-navy-800">{brief.summary}</p>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Unique Postings</div>
          <div className="mt-1 text-2xl font-bold text-navy-900">{brief.demand.unique_postings}</div>
          <div className="mt-1 text-[11px] text-slate-500">
            {brief.demand.duplicates_removed} duplicates removed
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Median Annual Salary</div>
          <div className="mt-1 text-2xl font-bold text-navy-900">
            {formatCurrency(comp.median_salary, comp.currency)}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {comp.postings_with_salary} disclosed postings
          </div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Salary Disclosure</div>
          <div className="mt-1 text-2xl font-bold text-navy-900">
            {comp.disclosure_percentage.toFixed(1)}%
          </div>
          <div className="mt-1 text-[11px] text-slate-500">Normalized to {comp.currency}/yr</div>
        </div>
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Posted Last 7 Days</div>
          <div className="mt-1 text-2xl font-bold text-navy-900">
            {brief.demand.posted_last_7_days}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            {brief.demand.remote_share_percentage.toFixed(1)}% remote-friendly
          </div>
        </div>
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-semibold text-navy-900">
            Most Demanded Skills (% of Postings)
          </h3>
          {skillData.length > 0 ? (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={skillData} layout="vertical" margin={{ left: 20, right: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis type="number" unit="%" fontSize={11} />
                  <YAxis type="category" dataKey="name" width={115} fontSize={11} />
                  <Tooltip formatter={(val: number) => [`${val}%`, "Share"]} />
                  <Bar dataKey="percentage" fill="#4F46E5" radius={[0, 6, 6, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-xs text-slate-500">No skills extracted.</p>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-semibold text-navy-900">
            Salary Distribution ({comp.currency} / year)
          </h3>
          {salaryDistData.length > 0 ? (
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={salaryDistData} margin={{ left: 10, right: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="label" fontSize={12} />
                  <YAxis fontSize={11} tickFormatter={(v) => `${Math.round(v / 1000)}k`} />
                  <Tooltip formatter={(val: number) => [formatCurrency(val, comp.currency), "Annual"]} />
                  <Bar dataKey="value" radius={[6, 6, 0, 0]}>
                    {salaryDistData.map((entry, idx) => (
                      <Cell
                        key={entry.label}
                        fill={idx === 2 ? "#4F46E5" : idx === 1 || idx === 3 ? "#818CF8" : "#CBD5E1"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-72 items-center justify-center rounded-xl bg-slate-50 text-xs text-slate-500">
              No valid disclosed salaries in this sample (we never invent pay estimates).
            </div>
          )}
        </div>
      </div>

      {/* Employers + Insights */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-4 text-sm font-semibold text-navy-900">Top Hiring Employers</h3>
          {employerData.length > 0 ? (
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={employerData} margin={{ left: 0, right: 10, bottom: 20 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="company" angle={-20} textAnchor="end" interval={0} fontSize={10} />
                  <YAxis fontSize={11} allowDecimals={false} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#0F172A" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-xs text-slate-500">No employer data.</p>
          )}
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3">
          <h3 className="text-sm font-semibold text-navy-900">Evidence-Backed Insights</h3>
          {brief.insights.map((ins, i) => (
            <div key={i} className="rounded-xl border border-slate-100 bg-slate-50 p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-navy-900">{ins.title}</span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    CONF_STYLES[ins.confidence]
                  }`}
                >
                  {ins.confidence} · n={ins.supporting_postings_count}
                </span>
              </div>
              <p className="mt-1 text-xs text-slate-600">{ins.finding}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Recommendations */}
      <div className="rounded-2xl border border-brand-200 bg-brand-50/40 p-6 shadow-sm">
        <h3 className="text-sm font-semibold text-navy-900">Hiring Campaign Recommendations</h3>
        <div className="mt-3 grid grid-cols-1 gap-4 md:grid-cols-3 text-xs">
          <div className="rounded-xl bg-white p-4 border border-brand-100">
            <div className="font-semibold text-slate-500 uppercase text-[10px]">Suggested Title</div>
            <div className="mt-1 text-sm font-bold text-navy-900">
              {brief.recommendations.suggested_job_title}
            </div>
          </div>
          <div className="rounded-xl bg-white p-4 border border-brand-100">
            <div className="font-semibold text-slate-500 uppercase text-[10px]">Salary Band</div>
            <div className="mt-1 text-sm font-bold text-navy-900">
              {brief.recommendations.salary_band_recommendation}
            </div>
          </div>
          <div className="rounded-xl bg-white p-4 border border-brand-100">
            <div className="font-semibold text-slate-500 uppercase text-[10px]">Lead JD Skills</div>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {brief.recommendations.lead_skills.map((s) => (
                <span
                  key={s}
                  className="rounded-full bg-brand-50 px-2.5 py-0.5 text-[11px] font-medium text-brand-700"
                >
                  {s}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Evidence & Assumptions */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-navy-900">Source Evidence References</h3>
          <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
            {brief.evidence.map((ev) => (
              <div
                key={ev.posting_id}
                className="flex items-center justify-between gap-3 rounded-lg bg-slate-50 px-3 py-2 text-xs"
              >
                <div className="min-w-0">
                  <div className="truncate font-medium text-navy-900">{ev.title}</div>
                  <div className="text-[11px] text-slate-500">
                    {ev.company}
                    {ev.salary_display ? ` · ${ev.salary_display}` : ""}
                  </div>
                </div>
                {ev.url && (
                  <a
                    href={ev.url}
                    target="_blank"
                    rel="noreferrer"
                    className="shrink-0 inline-flex items-center gap-1 text-brand-600 hover:underline"
                  >
                    Source <ExternalLink className="h-3 w-3" />
                  </a>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm space-y-3 text-xs">
          <h3 className="text-sm font-semibold text-navy-900">Assumptions & Limitations</h3>
          <ul className="list-disc space-y-1 pl-4 text-slate-600">
            {brief.run_notes.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
          {brief.run_notes.limitations.length > 0 && (
            <>
              <h4 className="font-semibold text-amber-800 pt-2">Limitations</h4>
              <ul className="list-disc space-y-1 pl-4 text-amber-900">
                {brief.run_notes.limitations.map((l, i) => (
                  <li key={i}>{l}</li>
                ))}
              </ul>
            </>
          )}
          <div className="pt-2 text-[11px] text-slate-400">
            Attempts: {brief.run_notes.search_attempts} · Batches:{" "}
            {brief.run_notes.batches_processed} (parallel={String(brief.run_notes.parallel_mode)}) ·
            Provider: {brief.run_notes.llm_provider}
          </div>
        </div>
      </div>
    </div>
  );
}
