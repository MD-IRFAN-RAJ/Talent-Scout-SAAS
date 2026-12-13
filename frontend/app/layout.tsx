import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Talent Market Scout — Joveo AI",
  description:
    "Supervisor-orchestrated, human-in-the-loop AI platform generating evidence-backed talent market intelligence briefs.",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="min-h-screen font-sans antialiased">
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur">
          <div className="mx-auto flex max-w-7xl items-center justify-between px-6 py-3.5">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-brand-600 text-sm font-bold text-white shadow-sm">
                TM
              </div>
              <div>
                <h1 className="text-base font-semibold text-navy-900 leading-tight">
                  Talent Market Scout
                </h1>
                <p className="text-xs text-slate-500">
                  Joveo AI Enablement · Evidence-Backed Hiring Intelligence
                </p>
              </div>
            </div>
            <span className="rounded-full bg-brand-50 px-3 py-1 text-xs font-medium text-brand-700 ring-1 ring-inset ring-brand-100">
              LangGraph · HITL · Parallel Send
            </span>
          </div>
        </header>
        <main className="mx-auto max-w-7xl px-6 py-8">{children}</main>
      </body>
    </html>
  );
}
