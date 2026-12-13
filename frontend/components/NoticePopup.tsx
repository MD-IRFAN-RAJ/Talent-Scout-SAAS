"use client";

import { AlertTriangle, RotateCcw, X } from "lucide-react";

interface Props {
  title: string;
  messages: string[];
  onDismiss: () => void;
  onRetry?: () => void;
}

export function NoticePopup({ title, messages, onDismiss, onRetry }: Props) {
  if (!messages || messages.length === 0) return null;

  return (
    <div className="fixed bottom-6 right-6 z-40 w-full max-w-sm rounded-2xl border border-amber-200 bg-white p-5 shadow-xl">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2 text-amber-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <h4 className="text-sm font-semibold">{title}</h4>
        </div>
        <button
          type="button"
          onClick={onDismiss}
          className="rounded-lg p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-600"
        >
          <X className="h-4 w-4" />
        </button>
      </div>
      <p className="mt-1.5 text-xs text-slate-600">
        Your run continued smoothly using healthy providers. Details:
      </p>
      <ul className="mt-2 max-h-28 space-y-1 overflow-y-auto rounded-lg bg-amber-50 p-2.5 text-[11px] text-amber-900">
        {messages.slice(0, 4).map((m, i) => (
          <li key={i} className="break-words">
            • {m}
          </li>
        ))}
      </ul>
      <div className="mt-3 flex justify-end gap-2">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RotateCcw className="h-3 w-3" /> Broaden / New Search
          </button>
        )}
        <button
          type="button"
          onClick={onDismiss}
          className="rounded-lg bg-navy-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-800"
        >
          Got it
        </button>
      </div>
    </div>
  );
}
