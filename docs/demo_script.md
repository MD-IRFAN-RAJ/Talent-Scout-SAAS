# Demo Walkthrough Script (2–3 Minutes)

1. **Intro (0:00 – 0:25)**
   - Introduce **Talent Market Scout** as a Supervisor-orchestrated, human-in-the-loop LangGraph application built for Joveo Customer Success Managers.
   - Highlight the core design principle: **deterministic Python for every number, LLMs only for semantic planning and executive narrative**.

2. **Architecture Snapshot (0:25 – 0:55)**
   - Show the Mermaid workflow in `docs/architecture.md` and `backend/app/agent/graph.py`.
   - Point out the two conditional edges: (1) clarify vs. skip, (2) enough postings vs. broaden (max 2 retries).
   - Highlight `Send` fan-out in `dispatch_parallel_batches` for >200 postings and global median merging.

3. **Live Demo — Ambiguous Request (0:55 – 1:50)**
   - Open `http://localhost:3000`.
   - Click the preset **Ambiguous: Engineer, Texas (HITL)** and hit **Start Market Analysis**.
   - Show the real-time SSE event log and the **Clarification Pause** (`interrupt()`).
   - Answer: `Software Engineer`, `Austin, TX`, `Senior`, then submit.
   - Show the second HITL pause: **Approve or Edit Search Plan**. Edit a title variant and approve.

4. **Market Intelligence Report (1:50 – 2:30)**
   - Walk through the executive summary, Hiring Outlook badge, Confidence indicator, Recharts skill frequency and salary percentile charts, top employers, evidence links, and assumptions/limitations.
   - Click **Export JSON** and **Export Markdown**.

5. **Close & Verification (2:30 – 2:50)**
   - Briefly mention `samples/clear_request/` and `samples/ambiguous_request/`, plus passing pytest suite with zero paid API calls.
