"""Deterministic market analytics: skills, salary, demand, and data quality.

All numerical calculations use Python / NumPy / Pandas so LLMs never invent
or approximate statistics. Batch merging combines raw counts and raw salary
observations before computing global percentiles (never averages batch medians).
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

import numpy as np

from app.agent.state import BatchAnalysisResult
from app.schemas.models import (
    ConfidenceLevel,
    DataQualitySummary,
    DemandAnalysis,
    EmployerStat,
    JobPosting,
    RecencyBucket,
    SalaryAnalysis,
    SkillAnalysis,
    SkillItem,
)

# Canonical skill taxonomy with spelling/alias normalization -> (canonical_name, category)
SKILL_SYNONYMS: dict[str, tuple[str, str]] = {
    # Data & BI
    "sql": ("SQL", "technical"),
    "mysql": ("MySQL", "technical"),
    "postgres": ("PostgreSQL", "technical"),
    "postgresql": ("PostgreSQL", "technical"),
    "psql": ("PostgreSQL", "technical"),
    "snowflake": ("Snowflake", "technical"),
    "bigquery": ("BigQuery", "technical"),
    "big query": ("BigQuery", "technical"),
    "redshift": ("Amazon Redshift", "technical"),
    "databricks": ("Databricks", "technical"),
    "spark": ("Apache Spark", "technical"),
    "pyspark": ("Apache Spark", "technical"),
    "etl": ("ETL", "technical"),
    "dbt": ("dbt", "technical"),
    "airflow": ("Apache Airflow", "technical"),
    "power bi": ("Power BI", "technical"),
    "powerbi": ("Power BI", "technical"),
    "tableau": ("Tableau", "technical"),
    "looker": ("Looker", "technical"),
    "excel": ("Excel", "technical"),
    "ms excel": ("Excel", "technical"),
    "google sheets": ("Google Sheets", "technical"),
    "pandas": ("Pandas", "technical"),
    "numpy": ("NumPy", "technical"),
    "scikit-learn": ("Scikit-learn", "technical"),
    "sklearn": ("Scikit-learn", "technical"),
    "tensorflow": ("TensorFlow", "technical"),
    "pytorch": ("PyTorch", "technical"),
    "statistics": ("Statistics", "domain"),
    "statistical analysis": ("Statistics", "domain"),
    "a/b testing": ("A/B Testing", "domain"),
    "ab testing": ("A/B Testing", "domain"),
    "analytics": ("Analytics", "domain"),
    "data visualization": ("Data Visualization", "domain"),
    "machine learning": ("Machine Learning", "technical"),
    "ml": ("Machine Learning", "technical"),
    "nlp": ("NLP", "technical"),
    "llm": ("LLMs", "technical"),
    "llms": ("LLMs", "technical"),
    "generative ai": ("Generative AI", "technical"),
    "genai": ("Generative AI", "technical"),
    # Programming & Engineering
    "python": ("Python", "technical"),
    "r": ("R", "technical"),
    "java": ("Java", "technical"),
    "javascript": ("JavaScript", "technical"),
    "js": ("JavaScript", "technical"),
    "typescript": ("TypeScript", "technical"),
    "ts": ("TypeScript", "technical"),
    "react": ("React", "technical"),
    "reactjs": ("React", "technical"),
    "next.js": ("Next.js", "technical"),
    "nextjs": ("Next.js", "technical"),
    "node.js": ("Node.js", "technical"),
    "nodejs": ("Node.js", "technical"),
    "fastapi": ("FastAPI", "technical"),
    "django": ("Django", "technical"),
    "flask": ("Flask", "technical"),
    "go": ("Go", "technical"),
    "golang": ("Go", "technical"),
    "c++": ("C++", "technical"),
    "c#": ("C#", "technical"),
    "rest api": ("REST API", "technical"),
    "restful": ("REST API", "technical"),
    "graphql": ("GraphQL", "technical"),
    "microservices": ("Microservices", "technical"),
    "system design": ("System Design", "domain"),
    "git": ("Git", "technical"),
    "github": ("Git", "technical"),
    "docker": ("Docker", "technical"),
    "kubernetes": ("Kubernetes", "technical"),
    "k8s": ("Kubernetes", "technical"),
    "terraform": ("Terraform", "technical"),
    "ci/cd": ("CI/CD", "technical"),
    "cicd": ("CI/CD", "technical"),
    "linux": ("Linux", "technical"),
    "aws": ("AWS", "technical"),
    "amazon web services": ("AWS", "technical"),
    "azure": ("Azure", "technical"),
    "gcp": ("GCP", "technical"),
    "google cloud": ("GCP", "technical"),
    "redis": ("Redis", "technical"),
    "kafka": ("Kafka", "technical"),
    "mongodb": ("MongoDB", "technical"),
    "mongo": ("MongoDB", "technical"),
    "jira": ("Jira", "technical"),
    # Product & Non-technical
    "product strategy": ("Product Strategy", "domain"),
    "roadmapping": ("Roadmapping", "domain"),
    "user research": ("User Research", "domain"),
    "okrs": ("OKRs", "domain"),
    "agile": ("Agile", "non_technical"),
    "scrum": ("Agile", "non_technical"),
    "communication": ("Communication", "non_technical"),
    "stakeholder management": ("Stakeholder Management", "non_technical"),
    "collaboration": ("Collaboration", "non_technical"),
    "cross-functional": ("Cross-functional Collaboration", "non_technical"),
    "cross-functional collaboration": ("Cross-functional Collaboration", "non_technical"),
    "problem solving": ("Problem Solving", "non_technical"),
    "leadership": ("Leadership", "non_technical"),
    "project management": ("Project Management", "non_technical"),
    "presentation": ("Presentation Skills", "non_technical"),
    "attention to detail": ("Attention to Detail", "non_technical"),
}

# Precompile safe regex matchers with word boundaries for short tokens
_COMPILED_PATTERNS: list[tuple[re.Pattern[str], str, str, str]] = []
for _alias, (_canon, _cat) in sorted(SKILL_SYNONYMS.items(), key=lambda kv: len(kv[0]), reverse=True):
    escaped = re.escape(_alias)
    if _alias in ("r", "go", "js", "ts", "ml"):
        # Avoid false positives on ordinary lowercase words like 'go' or single letter 'r'
        pattern = re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])")
    elif _alias in ("c++", "c#", "ci/cd", "a/b testing"):
        pattern = re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)
    else:
        pattern = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
    _COMPILED_PATTERNS.append((pattern, _alias, _canon, _cat))


def extract_skills_from_text(
    text: str, extra_skills: list[str] | None = None
) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Extract canonical skills ONCE per posting text.

    Returns:
        (canonical_to_category, canonical_to_raw_variants_matched)
    """
    found_categories: dict[str, str] = {}
    found_variants: dict[str, set[str]] = defaultdict(set)

    if not text:
        return found_categories, found_variants

    for pattern, alias, canonical, category in _COMPILED_PATTERNS:
        match = pattern.search(text)
        if match:
            matched_text = match.group(0)
            # For ultra-short tokens like 'R' or 'Go', require uppercase capitalization in text
            if alias in ("r", "go") and matched_text != alias.upper() and matched_text != alias.title():
                continue
            found_categories[canonical] = category
            found_variants[canonical].add(matched_text)

    # Also track any user-specified required skills even if not in the static dictionary
    for req_skill in extra_skills or []:
        cleaned = req_skill.strip()
        if not cleaned or len(cleaned) < 2:
            continue
        if cleaned.lower() in SKILL_SYNONYMS:
            continue
        if re.search(rf"\b{re.escape(cleaned)}\b", text, re.IGNORECASE):
            found_categories[cleaned] = "domain"
            found_variants[cleaned].add(cleaned)

    return found_categories, found_variants


def _bucket_age_days(posted_at: str | None, now: datetime) -> str:
    if not posted_at:
        return "Unknown date"
    try:
        dt = datetime.fromisoformat(posted_at.replace("Z", "+00:00"))
        days = max(0, (now - dt).days)
    except ValueError:
        return "Unknown date"
    if days <= 7:
        return "0-7 days"
    if days <= 14:
        return "8-14 days"
    if days <= 30:
        return "15-30 days"
    return "30+ days"


def analyze_batch(
    batch_index: int,
    postings: list[JobPosting],
    required_skills: list[str] | None = None,
) -> BatchAnalysisResult:
    """Process a single posting batch deterministically (safe for LangGraph `Send`)."""
    now = datetime.now(timezone.utc)
    skill_counts: Counter[str] = Counter()
    skill_categories: dict[str, str] = {}
    skill_variants: dict[str, set[str]] = defaultdict(set)
    skill_evidence: dict[str, list[str]] = defaultdict(list)

    salary_observations: list[float] = []
    salary_evidence_ids: list[str] = []
    salary_excluded_invalid = 0

    employer_counts: Counter[str] = Counter()
    recency_buckets: Counter[str] = Counter()
    remote_count = 0
    posted_last_7_days = 0
    posted_last_30_days = 0
    url_present_count = 0

    for posting in postings:
        employer_counts[posting.company] += 1
        if posting.is_remote:
            remote_count += 1
        if posting.url:
            url_present_count += 1

        bucket = _bucket_age_days(posting.posted_at, now)
        recency_buckets[bucket] += 1
        if bucket == "0-7 days":
            posted_last_7_days += 1
            posted_last_30_days += 1
        elif bucket in ("8-14 days", "15-30 days"):
            posted_last_30_days += 1

        # Skills (counted ONCE per posting)
        combined_text = f"{posting.title}\n{posting.description}"
        found_cats, found_vars = extract_skills_from_text(combined_text, extra_skills=required_skills)
        posting_skill_names = sorted(found_cats.keys())
        posting.skills = posting_skill_names
        for skill in posting_skill_names:
            skill_counts[skill] += 1
            skill_categories[skill] = found_cats[skill]
            skill_variants[skill].update(found_vars.get(skill, set()))
            if len(skill_evidence[skill]) < 5:
                skill_evidence[skill].append(posting.id)

        # Salary midpoint observation (retained raw for accurate global median/IQR)
        if posting.salary_disclosed:
            if posting.salary_min_annual is not None and posting.salary_max_annual is not None:
                midpoint = (posting.salary_min_annual + posting.salary_max_annual) / 2.0
                salary_observations.append(round(midpoint, 2))
                salary_evidence_ids.append(posting.id)
            elif posting.salary_min_annual is not None:
                salary_observations.append(round(posting.salary_min_annual, 2))
                salary_evidence_ids.append(posting.id)
            elif posting.salary_max_annual is not None:
                salary_observations.append(round(posting.salary_max_annual, 2))
                salary_evidence_ids.append(posting.id)
            else:
                salary_excluded_invalid += 1
        elif posting.salary_min_raw is not None or posting.salary_max_raw is not None:
            salary_excluded_invalid += 1

    return BatchAnalysisResult(
        batch_index=batch_index,
        posting_count=len(postings),
        skill_counts=dict(skill_counts),
        skill_categories=skill_categories,
        skill_variants={k: sorted(v) for k, v in skill_variants.items()},
        skill_evidence=dict(skill_evidence),
        salary_observations=salary_observations,
        salary_evidence_ids=salary_evidence_ids,
        salary_excluded_invalid=salary_excluded_invalid,
        employer_counts=dict(employer_counts),
        remote_count=remote_count,
        posted_last_7_days=posted_last_7_days,
        posted_last_30_days=posted_last_30_days,
        recency_buckets=dict(recency_buckets),
        url_present_count=url_present_count,
    )


def merge_batch_results(
    batch_results: list[BatchAnalysisResult],
    currency: str,
    raw_postings_fetched: int,
    duplicates_removed: int,
    irrelevant_filtered: int,
) -> tuple[SkillAnalysis, SalaryAnalysis, DemandAnalysis, DataQualitySummary]:
    """Merge parallel batch outputs into globally exact statistics."""
    total_postings = sum(b["posting_count"] for b in batch_results)
    currency = currency.upper()

    # 1. Merge skills
    skill_counts: Counter[str] = Counter()
    skill_categories: dict[str, str] = {}
    skill_variants: dict[str, set[str]] = defaultdict(set)
    skill_evidence: dict[str, list[str]] = defaultdict(list)

    # 2. Merge salary raw observations (NEVER average batch medians!)
    all_salary_obs: list[float] = []
    all_salary_ev: list[str] = []
    excluded_invalid = 0

    # 3. Merge demand & employers
    employer_counts: Counter[str] = Counter()
    recency_counts: Counter[str] = Counter()
    remote_count = 0
    last_7 = 0
    last_30 = 0
    url_present = 0

    for batch in batch_results:
        for skill, count in batch["skill_counts"].items():
            skill_counts[skill] += count
        skill_categories.update(batch["skill_categories"])
        for skill, variants in batch["skill_variants"].items():
            skill_variants[skill].update(variants)
        for skill, ev_ids in batch["skill_evidence"].items():
            for ev in ev_ids:
                if ev not in skill_evidence[skill] and len(skill_evidence[skill]) < 6:
                    skill_evidence[skill].append(ev)

        all_salary_obs.extend(batch["salary_observations"])
        all_salary_ev.extend(batch["salary_evidence_ids"])
        excluded_invalid += batch["salary_excluded_invalid"]

        for emp, cnt in batch["employer_counts"].items():
            employer_counts[emp] += cnt
        for bucket, cnt in batch["recency_buckets"].items():
            recency_counts[bucket] += cnt
        remote_count += batch["remote_count"]
        last_7 += batch["posted_last_7_days"]
        last_30 += batch["posted_last_30_days"]
        url_present += batch["url_present_count"]

    # Build SkillAnalysis
    denom = max(total_postings, 1)
    all_skill_items: list[SkillItem] = []
    for skill, count in skill_counts.most_common():
        cat = skill_categories.get(skill, "technical")
        all_skill_items.append(
            SkillItem(
                name=skill,
                category=cat if cat in ("technical", "non_technical", "domain") else "technical",
                count=count,
                percentage=round((count / denom) * 100.0, 1),
                merged_variants=sorted(skill_variants.get(skill, set())),
                evidence_ids=skill_evidence.get(skill, []),
            )
        )

    skills_analysis = SkillAnalysis(
        total_postings_analyzed=total_postings,
        unique_skills_found=len(all_skill_items),
        top_skills=all_skill_items[:15],
        technical_skills=[s for s in all_skill_items if s.category == "technical"][:12],
        non_technical_skills=[s for s in all_skill_items if s.category == "non_technical"][:8],
    )

    # Build SalaryAnalysis (exact global percentiles via NumPy)
    notes: list[str] = []
    if all_salary_obs:
        arr = np.array(all_salary_obs, dtype=float)
        min_sal = float(np.min(arr))
        p25_sal = float(np.percentile(arr, 25))
        median_sal = float(np.median(arr))
        p75_sal = float(np.percentile(arr, 75))
        max_sal = float(np.max(arr))
        disclosure_pct = round((len(all_salary_obs) / denom) * 100.0, 1)
        notes.append(f"Computed globally across {len(all_salary_obs)} disclosed annual-normalized observations.")
    else:
        min_sal = p25_sal = median_sal = p75_sal = max_sal = None
        disclosure_pct = 0.0
        notes.append("No valid disclosed salaries were available; compensation figures are intentionally omitted.")

    if excluded_invalid > 0:
        notes.append(f"Excluded {excluded_invalid} invalid or out-of-range salary record(s).")

    salary_analysis = SalaryAnalysis(
        currency=currency,
        period="annual",
        total_postings=total_postings,
        postings_with_salary=len(all_salary_obs),
        disclosure_percentage=disclosure_pct,
        min_salary=round(min_sal, 2) if min_sal is not None else None,
        p25_salary=round(p25_sal, 2) if p25_sal is not None else None,
        median_salary=round(median_sal, 2) if median_sal is not None else None,
        p75_salary=round(p75_sal, 2) if p75_sal is not None else None,
        max_salary=round(max_sal, 2) if max_sal is not None else None,
        excluded_invalid_count=excluded_invalid,
        notes=notes,
        observations=all_salary_obs,
        evidence_ids=all_salary_ev[:20],
    )

    # Build DemandAnalysis
    top_employers = [
        EmployerStat(
            company=comp,
            posting_count=cnt,
            share_percentage=round((cnt / denom) * 100.0, 1),
        )
        for comp, cnt in employer_counts.most_common(10)
    ]
    bucket_order = ["0-7 days", "8-14 days", "15-30 days", "30+ days", "Unknown date"]
    recency_dist = [
        RecencyBucket(
            label=label,
            count=recency_counts.get(label, 0),
            percentage=round((recency_counts.get(label, 0) / denom) * 100.0, 1),
        )
        for label in bucket_order
        if recency_counts.get(label, 0) > 0
    ]

    demand_analysis = DemandAnalysis(
        unique_postings=total_postings,
        raw_postings_fetched=raw_postings_fetched,
        duplicates_removed=duplicates_removed,
        irrelevant_filtered=irrelevant_filtered,
        top_employers=top_employers,
        recency_distribution=recency_dist,
        posted_last_7_days=last_7,
        posted_last_30_days=last_30,
        remote_share_percentage=round((remote_count / denom) * 100.0, 1),
        evidence_ids=all_salary_ev[:10],
    )

    # Build DataQualitySummary & confidence tag
    quality = compute_data_quality(
        total_postings=total_postings,
        disclosure_pct=disclosure_pct,
        posted_last_30_days=last_30,
        url_present=url_present,
    )

    return skills_analysis, salary_analysis, demand_analysis, quality


def compute_data_quality(
    total_postings: int,
    disclosure_pct: float,
    posted_last_30_days: int,
    url_present: int,
) -> DataQualitySummary:
    """Compute transparent confidence score and threshold-based tag."""
    if total_postings == 0:
        return DataQualitySummary(
            overall_score=0.0,
            overall_confidence="Low",
            rationale="Zero relevant postings were retrieved; market conclusions cannot be verified.",
            flags=["No postings retrieved"],
        )

    sample_score = min(1.0, total_postings / 40.0)
    disclosure_score = min(1.0, disclosure_pct / 60.0)
    recency_score = min(1.0, (posted_last_30_days / max(total_postings, 1)) / 0.8)
    url_score = url_present / max(total_postings, 1)

    overall = round(
        0.45 * sample_score + 0.25 * disclosure_score + 0.15 * recency_score + 0.15 * url_score,
        3,
    )

    flags: list[str] = []
    if total_postings < 15:
        flags.append(f"Small sample size ({total_postings} postings < 15)")
    if disclosure_pct < 30.0:
        flags.append(f"Low salary disclosure ({disclosure_pct:.1f}%)")
    if url_score < 0.8:
        flags.append("Some postings are missing source URLs")

    confidence: ConfidenceLevel
    if total_postings >= 25 and overall >= 0.72:
        confidence = "High"
        rationale = f"Strong evidence across {total_postings} unique postings with {disclosure_pct:.1f}% salary disclosure."
    elif total_postings >= 10 and overall >= 0.45:
        confidence = "Medium"
        rationale = f"Moderate evidence across {total_postings} postings; share directional findings with caveats."
    else:
        confidence = "Low"
        rationale = f"Limited evidence ({total_postings} postings, {disclosure_pct:.1f}% salary disclosure); directional only."

    return DataQualitySummary(
        sample_size_score=round(sample_score, 3),
        salary_disclosure_score=round(disclosure_score, 3),
        recency_score=round(recency_score, 3),
        url_coverage_score=round(url_score, 3),
        overall_score=overall,
        overall_confidence=confidence,
        rationale=rationale,
        flags=flags,
    )


def tag_confidence_by_count(count: int) -> ConfidenceLevel:
    """Explicit, documented per-insight confidence threshold rule."""
    if count >= 25:
        return "High"
    if count >= 10:
        return "Medium"
    return "Low"
