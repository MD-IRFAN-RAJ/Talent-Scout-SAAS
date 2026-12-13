"""Structured MarketBrief assembly and clean Markdown rendering."""

from __future__ import annotations

from app.core.llm import invoke_structured_with_fallback
from app.schemas.models import (
    ClarificationQuestion,
    DataQualitySummary,
    DemandAnalysis,
    EvidenceReference,
    HiringOutlook,
    HiringRequest,
    JobPosting,
    MarketBrief,
    MarketInsight,
    NarrativeSynthesisOutput,
    Recommendation,
    RunNotes,
    SalaryAnalysis,
    SkillAnalysis,
)
from app.services.analytics import tag_confidence_by_count


def format_currency(amount: float | None, currency: str) -> str:
    if amount is None:
        return "N/A"
    symbol = {"USD": "$", "INR": "₹", "GBP": "£", "EUR": "€", "CAD": "C$", "AUD": "A$", "SGD": "S$"}.get(
        currency.upper(), f"{currency.upper()} "
    )
    return f"{symbol}{amount:,.0f}"


def _derive_deterministic_outlook(
    demand: DemandAnalysis,
    salary: SalaryAnalysis,
    skills: SkillAnalysis,
) -> tuple[HiringOutlook, str]:
    """Transparent heuristic outlook used when LLM is unavailable or as sanity baseline."""
    n = demand.unique_postings
    recent_ratio = demand.posted_last_7_days / max(n, 1)
    top_emp_share = demand.top_employers[0].share_percentage if demand.top_employers else 0.0

    if n >= 45 and recent_ratio >= 0.30 and len(demand.top_employers) >= 8:
        return (
            "Hard to fill",
            f"High active demand ({n} unique postings, {demand.posted_last_7_days} in the last 7 days) across many competing employers.",
        )
    if n >= 20 or top_emp_share >= 15.0 or (salary.p75_salary and salary.median_salary and salary.p75_salary > salary.median_salary * 1.25):
        return (
            "Competitive",
            f"{n} active postings with overlapping skill demands mean pay band and ad clarity directly drive apply volume.",
        )
    return (
        "Favourable",
        f"Moderate active posting volume ({n} postings) indicates relatively lower immediate competition for candidates.",
    )


def build_insights(
    request: HiringRequest,
    demand: DemandAnalysis,
    salary: SalaryAnalysis,
    skills: SkillAnalysis,
    quality: DataQualitySummary,
    evidence_ids: list[str],
) -> list[MarketInsight]:
    """Build strictly evidence-grounded MarketInsight objects."""
    insights: list[MarketInsight] = []
    n = demand.unique_postings

    insights.append(
        MarketInsight(
            category="demand",
            title="Active Hiring Volume & Freshness",
            finding=(
                f"Identified {n} unique relevant postings for {request.role} in {request.location}, "
                f"with {demand.posted_last_7_days} posted in the last 7 days and "
                f"{demand.remote_share_percentage:.1f}% mentioning remote flexibility."
            ),
            confidence=tag_confidence_by_count(n),
            supporting_postings_count=n,
            evidence_ids=evidence_ids[:4],
        )
    )

    if salary.postings_with_salary > 0:
        insights.append(
            MarketInsight(
                category="compensation",
                title="Disclosed Compensation Range",
                finding=(
                    f"Across {salary.postings_with_salary} postings disclosing pay ({salary.disclosure_percentage:.1f}%), "
                    f"the median annual salary is {format_currency(salary.median_salary, salary.currency)} "
                    f"(middle 50%: {format_currency(salary.p25_salary, salary.currency)} – "
                    f"{format_currency(salary.p75_salary, salary.currency)})."
                ),
                confidence=tag_confidence_by_count(salary.postings_with_salary),
                supporting_postings_count=salary.postings_with_salary,
                evidence_ids=salary.evidence_ids[:4],
            )
        )
    else:
        insights.append(
            MarketInsight(
                category="compensation",
                title="Missing Salary Disclosure",
                finding=(
                    f"0 of {n} analyzed postings disclosed valid salary bands. "
                    "We intentionally avoid fabricating estimates; benchmark pay internally before launch."
                ),
                confidence="Low",
                supporting_postings_count=n,
                evidence_ids=[],
            )
        )

    if skills.top_skills:
        top3 = skills.top_skills[:3]
        top3_str = ", ".join(f"{s.name} ({s.percentage:.0f}%)" for s in top3)
        insights.append(
            MarketInsight(
                category="skills",
                title="Most Requested Core Skills",
                finding=f"Employers most frequently request {top3_str}. Each skill is counted at most once per posting.",
                confidence=tag_confidence_by_count(n),
                supporting_postings_count=n,
                evidence_ids=top3[0].evidence_ids[:4],
            )
        )

    if demand.top_employers:
        leaders = ", ".join(f"{e.company} ({e.posting_count})" for e in demand.top_employers[:3])
        insights.append(
            MarketInsight(
                category="employers",
                title="Top Hiring Employers",
                finding=f"Leading recruiters in this sample include {leaders}.",
                confidence=tag_confidence_by_count(n),
                supporting_postings_count=n,
                evidence_ids=evidence_ids[:3],
            )
        )

    if quality.flags:
        insights.append(
            MarketInsight(
                category="quality",
                title="Data Quality Caveats",
                finding="; ".join(quality.flags) + ".",
                confidence="Medium" if quality.overall_confidence == "High" else "Low",
                supporting_postings_count=n,
                evidence_ids=[],
            )
        )

    return insights


def build_evidence_list(postings: list[JobPosting], limit: int = 12) -> list[EvidenceReference]:
    """Select representative postings with source URLs for traceable evidence."""
    refs: list[EvidenceReference] = []
    # Prefer postings with both salary disclosed and URL present
    ordered = sorted(
        postings,
        key=lambda p: (int(p.salary_disclosed), int(bool(p.url)), p.relevance_score),
        reverse=True,
    )
    for p in ordered[:limit]:
        sal_disp = None
        if p.salary_disclosed and (p.salary_min_annual or p.salary_max_annual):
            if p.salary_min_annual and p.salary_max_annual:
                sal_disp = f"{format_currency(p.salary_min_annual, p.salary_currency)} - {format_currency(p.salary_max_annual, p.salary_currency)}/yr"
            else:
                val = p.salary_min_annual or p.salary_max_annual
                sal_disp = f"{format_currency(val, p.salary_currency)}/yr"
        refs.append(
            EvidenceReference(
                posting_id=p.id,
                source_id=p.source_id,
                title=p.title,
                company=p.company,
                url=p.url,
                salary_display=sal_disp,
            )
        )
    return refs


def build_market_brief(
    analysis_id: str,
    request: HiringRequest,
    postings: list[JobPosting],
    demand: DemandAnalysis,
    salary: SalaryAnalysis,
    skills: SkillAnalysis,
    quality: DataQualitySummary,
    clarification_questions: list[ClarificationQuestion],
    clarification_answers: dict[str, str],
    search_attempts: int,
    batches_processed: int,
    parallel_mode: bool,
    data_source: str,
    llm_provider: str,
    warnings: list[str],
    errors: list[str],
) -> MarketBrief:
    """Assemble the complete Pydantic MarketBrief (LLM writes prose only; Python owns all numbers)."""
    evidence = build_evidence_list(postings, limit=12)
    ev_ids = [e.posting_id for e in evidence]
    insights = build_insights(request, demand, salary, skills, quality, ev_ids)

    det_outlook, det_reason = _derive_deterministic_outlook(demand, salary, skills)
    lead_skills = [s.name for s in skills.top_skills[:6]]

    if salary.p25_salary is not None and salary.p75_salary is not None:
        salary_band = (
            f"{format_currency(salary.p25_salary, salary.currency)} – "
            f"{format_currency(salary.p75_salary, salary.currency)} annually "
            f"(median {format_currency(salary.median_salary, salary.currency)})"
        )
    else:
        salary_band = "Insufficient disclosed salary data — validate internally before publishing"

    # Optional capable LLM call strictly for executive prose & title recommendation
    top_skills_brief = ", ".join(f"{s.name} ({s.percentage:.0f}%)" for s in skills.top_skills[:6]) or "none detected"
    top_emp_brief = ", ".join(f"{e.company} ({e.posting_count})" for e in demand.top_employers[:5]) or "none"

    llm_narrative = invoke_structured_with_fallback(
        schema=NarrativeSynthesisOutput,
        system_prompt=(
            "You are a senior recruitment market strategist preparing a client-facing Talent Market Brief for Joveo. "
            "Use ONLY the exact numbers provided in the prompt. NEVER invent salaries, counts, or percentages. "
            "Classify hiring_outlook as exactly one of: Favourable, Competitive, Hard to fill."
        ),
        user_prompt=(
            f"Role: {request.role}\n"
            f"Location: {request.location}\n"
            f"Work mode preference: {request.work_mode}\n"
            f"Unique postings analyzed: {demand.unique_postings} (last 7 days: {demand.posted_last_7_days})\n"
            f"Salary disclosure: {salary.disclosure_percentage:.1f}% ({salary.postings_with_salary} postings)\n"
            f"Salary band: {salary_band}\n"
            f"Top skills: {top_skills_brief}\n"
            f"Top employers: {top_emp_brief}\n"
            f"Overall confidence: {quality.overall_confidence}\n"
            f"Data source: {data_source}\n"
        ),
        tier="smart",
        fallback_tier="fast",
    )

    if llm_narrative:
        summary = llm_narrative.summary
        outlook = llm_narrative.hiring_outlook
        outlook_reason = llm_narrative.outlook_reason
        suggested_title = llm_narrative.suggested_job_title
        sourcing_notes = llm_narrative.sourcing_notes
        extra_assumptions = llm_narrative.additional_assumptions
    else:
        summary = (
            f"Analysis of {demand.unique_postings} unique job postings for {request.role} in {request.location} "
            f"shows {demand.posted_last_7_days} listings posted in the past 7 days and "
            f"{salary.disclosure_percentage:.1f}% disclosing pay. "
            f"Top recurring skills include {', '.join(lead_skills[:3]) if lead_skills else 'not clearly specified'}."
        )
        outlook = det_outlook
        outlook_reason = det_reason
        suggested_title = request.role.title()
        sourcing_notes = [
            "Lead the job description with the top 3-5 required skills to improve candidate relevance.",
            "Disclose a clear salary range to increase apply-start conversion on competitive boards."
            if salary.disclosure_percentage < 50
            else "Match or beat the market median to stay competitive with active employers.",
            "Refresh campaign copy weekly and monitor publisher-level CPA."
            if demand.posted_last_7_days > 5
            else "Expand reach across regional hubs or remote-friendly titles if applicant flow is slow.",
        ]
        extra_assumptions = []

    assumptions = [
        f"All salaries normalized to annual {salary.currency} using hourly=2080 hrs/yr, monthly=12 mo/yr, and static reference FX rates.",
        "Each canonical skill is counted at most once per unique posting after synonym merging (e.g., Postgres -> PostgreSQL).",
        "Confidence tags: High (>=25 postings & quality score >=0.72), Medium (>=10 postings & score >=0.45), Low otherwise.",
    ] + extra_assumptions

    limitations: list[str] = list(quality.flags)
    if data_source == "mock_fixture":
        limitations.insert(
            0,
            "MOCK FIXTURE DATA: Generated deterministically for development/offline demonstration; NOT live market intelligence.",
        )
    if search_attempts >= 3 and demand.unique_postings < 15:
        limitations.append("Search expansion retry limit (2 retries) reached; report uses all available unique postings.")

    run_notes = RunNotes(
        clarification_questions=clarification_questions,
        clarification_answers=clarification_answers,
        search_attempts=search_attempts,
        batches_processed=batches_processed,
        parallel_mode=parallel_mode,
        raw_postings_fetched=demand.raw_postings_fetched,
        unique_postings_analyzed=demand.unique_postings,
        data_source=data_source,
        llm_provider=llm_provider,
        assumptions=assumptions,
        limitations=limitations,
        warnings=warnings,
        errors=errors,
    )

    return MarketBrief(
        analysis_id=analysis_id,
        role=request.role,
        location=request.location,
        summary=summary,
        hiring_outlook=outlook,
        outlook_reason=outlook_reason,
        overall_confidence=quality.overall_confidence,
        demand=demand,
        compensation=salary,
        skills=skills,
        quality=quality,
        insights=insights,
        recommendations=Recommendation(
            suggested_job_title=suggested_title,
            salary_band_recommendation=salary_band,
            lead_skills=lead_skills,
            sourcing_notes=sourcing_notes,
        ),
        evidence=evidence,
        run_notes=run_notes,
    )


def render_markdown_report(brief: MarketBrief) -> str:
    """Render a clean, client-ready Markdown Talent Market Brief."""
    comp = brief.compensation
    lines: list[str] = [
        f"# Talent Market Brief: {brief.role} — {brief.location}",
        "",
        f"> **Hiring Outlook:** `{brief.hiring_outlook}` — {brief.outlook_reason}  ",
        f"> **Overall Confidence:** `{brief.overall_confidence}` ({brief.demand.unique_postings} unique postings analyzed)  ",
        f"> **Data Source:** `{brief.run_notes.data_source}`",
        "",
    ]

    if brief.run_notes.data_source == "mock_fixture":
        lines += [
            "> **Note:** This brief was generated from clearly labeled deterministic mock fixtures for development/testing, not live Adzuna API postings.",
            "",
        ]

    lines += [
        "## Executive Summary",
        brief.summary,
        "",
        "## Key Metrics",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Unique Relevant Postings | {brief.demand.unique_postings} |",
        f"| Duplicates Removed | {brief.demand.duplicates_removed} |",
        f"| Posted Last 7 Days | {brief.demand.posted_last_7_days} |",
        f"| Remote Share | {brief.demand.remote_share_percentage:.1f}% |",
        f"| Salary Disclosure Rate | {comp.disclosure_percentage:.1f}% ({comp.postings_with_salary}/{comp.total_postings}) |",
        f"| Median Annual Salary ({comp.currency}) | {format_currency(comp.median_salary, comp.currency)} |",
        f"| Middle 50% Range (P25–P75) | {format_currency(comp.p25_salary, comp.currency)} – {format_currency(comp.p75_salary, comp.currency)} |",
        "",
        "## Market Insights",
    ]

    for ins in brief.insights:
        lines.append(
            f"- **[{ins.confidence}] {ins.title}** *(n={ins.supporting_postings_count})*: {ins.finding}"
        )

    lines += ["", "## Top Requested Skills"]
    if brief.skills.top_skills:
        lines += ["| Skill | Category | Postings | Share |", "| --- | --- | --- | --- |"]
        for s in brief.skills.top_skills[:12]:
            lines.append(f"| {s.name} | {s.category} | {s.count} | {s.percentage:.1f}% |")
    else:
        lines.append("_No canonical skills extracted._")

    lines += ["", "## Top Hiring Employers"]
    if brief.demand.top_employers:
        lines += ["| Employer | Postings | Share |", "| --- | --- | --- |"]
        for e in brief.demand.top_employers[:10]:
            lines.append(f"| {e.company} | {e.posting_count} | {e.share_percentage:.1f}% |")
    else:
        lines.append("_No employer concentration data available._")

    rec = brief.recommendations
    lines += [
        "",
        "## Hiring Recommendations",
        f"- **Suggested Job Title:** {rec.suggested_job_title}",
        f"- **Recommended Salary Band:** {rec.salary_band_recommendation}",
        f"- **Lead Skills for JD:** {', '.join(rec.lead_skills) if rec.lead_skills else 'N/A'}",
    ]
    for note in rec.sourcing_notes:
        lines.append(f"- {note}")

    lines += ["", "## Evidence References"]
    if brief.evidence:
        for ev in brief.evidence[:10]:
            sal = f" — {ev.salary_display}" if ev.salary_display else ""
            link = f"[{ev.title}]({ev.url})" if ev.url else ev.title
            lines.append(f"- `{ev.posting_id}` {link} at **{ev.company}**{sal}")
    else:
        lines.append("_No underlying posting references recorded._")

    rn = brief.run_notes
    lines += [
        "",
        "## Run Notes, Assumptions & Limitations",
        f"- **Search Attempts:** {rn.search_attempts}",
        f"- **Batches Processed:** {rn.batches_processed} (`parallel_mode={rn.parallel_mode}`)",
        f"- **Raw Fetched → Unique Analyzed:** {rn.raw_postings_fetched} → {rn.unique_postings_analyzed}",
    ]
    if rn.clarification_questions:
        lines.append("- **Clarification Questions & Answers:**")
        for q in rn.clarification_questions:
            ans = rn.clarification_answers.get(q.id, "(no answer provided)")
            lines.append(f"  - *{q.question}* → {ans}")
    if rn.assumptions:
        lines.append("- **Assumptions:**")
        for a in rn.assumptions:
            lines.append(f"  - {a}")
    if rn.limitations:
        lines.append("- **Limitations:**")
        for lim in rn.limitations:
            lines.append(f"  - {lim}")

    return "\n".join(lines) + "\n"
