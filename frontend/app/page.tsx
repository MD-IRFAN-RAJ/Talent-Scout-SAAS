"use client";

import { useState } from "react";
import { NewAnalysisForm } from "@/components/NewAnalysisForm";
import { ExecutionView } from "@/components/ExecutionView";
import { ReportView } from "@/components/ReportView";
import { DataSourcesPanel } from "@/components/DataSourcesPanel";
import { WaitingExperience } from "@/components/WaitingExperience";
import { NoticePopup } from "@/components/NoticePopup";
import { useAnalysisEvents } from "@/hooks/useAnalysisEvents";
import { createAnalysis, getAnalysis, getReport, resumeAnalysis } from "@/services/api";
import type {
  AnalysisReportResponse,
  AnalysisStatusResponse,
  HiringRequest,
  SearchPlan,
} from "@/services/types";

type Screen = "new" | "execution" | "report";

export default function HomePage() {
  const [screen, setScreen] = useState<Screen>("new");
  const [analysisId, setAnalysisId] = useState<string | null>(null);
  const [status, setStatus] = useState<AnalysisStatusResponse | null>(null);
  const [report, setReport] = useState<AnalysisReportResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [resuming, setResuming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notices, setNotices] = useState<string[]>([]);

  const { events, connected } = useAnalysisEvents(analysisId);

  const handleStart = async (req: HiringRequest) => {
    setError(null);
    setLoading(true);
    try {
      const created = await createAnalysis(req);
      setAnalysisId(created.id);
      const st = await getAnalysis(created.id);
      setStatus(st);
      if (st.status === "completed") {
        const rep = await getReport(created.id);
        setReport(rep);
        setScreen("report");
      } else {
        setScreen("execution");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to start analysis.");
    } finally {
      setLoading(false);
    }
  };

  const handleClarification = async (answers: Record<string, string>) => {
    if (!analysisId) return;
    setError(null);
    setResuming(true);
    try {
      const updated = await resumeAnalysis(analysisId, { type: "clarification", answers });
      setStatus(updated);
      if (updated.status === "completed") {
        const rep = await getReport(analysisId);
        setReport(rep);
        setScreen("report");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resume analysis.");
    } finally {
      setResuming(false);
    }
  };

  const handleApprovePlan = async (plan: SearchPlan) => {
    if (!analysisId) return;
    setError(null);
    setResuming(true);
    try {
      const updated = await resumeAnalysis(analysisId, {
        type: "search_plan_approval",
        approved: true,
        search_plan: plan,
      });
      setStatus(updated);
      const combinedWarnings = [...(updated.errors || []), ...(updated.warnings || [])];
      if (combinedWarnings.length > 0) {
        setNotices(combinedWarnings);
      }
      if (updated.status === "completed") {
        const rep = await getReport(analysisId);
        setReport(rep);
        setScreen("report");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to approve search plan.");
    } finally {
      setResuming(false);
    }
  };

  const handleReset = () => {
    setScreen("new");
    setAnalysisId(null);
    setStatus(null);
    setReport(null);
    setError(null);
    setNotices([]);
  };

  return (
    <div className="space-y-6">
      <WaitingExperience
        active={loading || resuming}
        label={loading ? "Initializing Supervisor" : "Fetching & Analyzing Live Jobs"}
      />
      <NoticePopup
        title="Some data sources had warnings"
        messages={notices}
        onDismiss={() => setNotices([])}
        onRetry={() => {
          setNotices([]);
          handleReset();
        }}
      />
      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {screen === "new" && (
        <div className="space-y-6">
          <NewAnalysisForm onSubmit={handleStart} loading={loading} />
          <DataSourcesPanel />
        </div>
      )}

      {screen === "execution" && status && (
        <ExecutionView
          status={status}
          events={events}
          sseConnected={connected}
          resuming={resuming}
          onSubmitClarification={handleClarification}
          onApprovePlan={handleApprovePlan}
        />
      )}

      {screen === "report" && report && (
        <ReportView report={report} onStartNew={handleReset} />
      )}
    </div>
  );
}
