"""Deterministic local fixture generator ONLY for development, tests, and offline demos.

Every record produced here carries `_source: "mock_fixture"` so it is never
mistaken for live Adzuna market intelligence.
"""

from __future__ import annotations

import hashlib
import random
from datetime import datetime, timedelta, timezone
from typing import Any

from app.services.adzuna_client import CURRENCY_BY_COUNTRY, infer_country_code

_COMPANIES = [
    "Northstar Analytics",
    "Vertex Systems",
    "PulseHealth Tech",
    "Kestrel Cloud",
    "BlueFin Digital",
    "Summit AI Labs",
    "Horizon Commerce",
    "Gridline Logistics",
    "Meridian FinTech",
    "Crestview Data",
    "Aperture Robotics",
    "Harborview SaaS",
    "Optima Retail",
    "Bridgeway Health",
    "Beacon Energy",
    "Cobalt Security",
]

_SKILL_PACKS: dict[str, list[str]] = {
    "data": [
        "SQL", "Python", "Excel", "Tableau", "Power BI", "PostgreSQL",
        "Pandas", "NumPy", "A/B Testing", "Statistics", "ETL", "Looker",
        "Snowflake", "BigQuery", "Communication", "Stakeholder Management",
    ],
    "software": [
        "Python", "TypeScript", "JavaScript", "React", "Node.js", "PostgreSQL",
        "Docker", "Kubernetes", "AWS", "REST API", "Git", "CI/CD",
        "Microservices", "SQL", "System Design", "Agile",
    ],
    "engineer": [
        "Python", "SQL", "AWS", "Docker", "Kubernetes", "Terraform",
        "Git", "CI/CD", "Linux", "System Design", "Communication",
        "PostgreSQL", "Problem Solving", "Agile",
    ],
    "product": [
        "Product Strategy", "Roadmapping", "SQL", "A/B Testing", "Stakeholder Management",
        "Agile", "Jira", "Analytics", "User Research", "Communication",
        "Cross-functional Collaboration", "OKRs",
    ],
    "default": [
        "Communication", "Problem Solving", "Project Management", "Excel",
        "SQL", "Stakeholder Management", "Analytics", "Python", "Agile",
        "Collaboration",
    ],
}

_SALARY_BASE_BY_CURRENCY: dict[str, tuple[int, int]] = {
    "INR": (700_000, 1_900_000),
    "USD": (85_000, 165_000),
    "GBP": (45_000, 92_000),
    "EUR": (50_000, 98_000),
    "CAD": (75_000, 145_000),
    "AUD": (90_000, 160_000),
    "SGD": (72_000, 140_000),
}


def _pick_skill_pack(role: str) -> list[str]:
    low = role.lower()
    if any(k in low for k in ("data", "analyst", "bi ", "analytics")):
        return _SKILL_PACKS["data"]
    if any(k in low for k in ("software", "backend", "frontend", "full stack", "developer")):
        return _SKILL_PACKS["software"]
    if "product" in low:
        return _SKILL_PACKS["product"]
    if "engineer" in low:
        return _SKILL_PACKS["engineer"]
    return _SKILL_PACKS["default"]


def generate_mock_postings(
    what: str,
    where: str,
    country: str | None = None,
    count: int = 35,
    max_days_old: int = 30,
    seed_suffix: str = "",
) -> list[dict[str, Any]]:
    """Return deterministic fixture job dicts shaped identically to Adzuna API output."""
    cc = (country or infer_country_code(where)).lower()
    currency = CURRENCY_BY_COUNTRY.get(cc, "USD")
    lo, hi = _SALARY_BASE_BY_CURRENCY.get(currency, (80_000, 150_000))

    seed_int = int(hashlib.md5(f"{what}|{where}|{cc}|{seed_suffix}".encode()).hexdigest()[:8], 16)
    rng = random.Random(seed_int)
    skill_pack = _pick_skill_pack(what)
    now = datetime.now(timezone.utc)

    results: list[dict[str, Any]] = []
    title_prefixes = ["", "Senior ", "Junior ", "Lead ", "Associate ", ""]
    title_suffixes = ["", " - Remote", " (Hybrid)", " II", ""]

    for i in range(count):
        company = rng.choice(_COMPANIES)
        prefix = rng.choice(title_prefixes)
        suffix = rng.choice(title_suffixes)
        title = f"{prefix}{what.strip().title()}{suffix}".strip()

        days_ago = rng.randint(0, max(1, max_days_old))
        created_at = (now - timedelta(days=days_ago, hours=rng.randint(0, 23))).strftime(
            "%Y-%m-%dT%H:%M:%SZ"
        )

        # ~68% disclose salary; mix in occasional monthly/hourly strings to exercise normalization
        discloses = rng.random() < 0.68
        salary_min: float | None = None
        salary_max: float | None = None
        salary_snippet = ""
        if discloses:
            mid = rng.uniform(lo, hi)
            spread = mid * rng.uniform(0.10, 0.22)
            salary_min = round(mid - spread / 2, -2)
            salary_max = round(mid + spread / 2, -2)
            salary_snippet = f" Compensation: {currency} {int(salary_min):,} - {int(salary_max):,} per year."

        selected_skills = rng.sample(skill_pack, k=min(len(skill_pack), rng.randint(4, 7)))
        # Intentionally include spelling variants so synonym merging is exercised
        display_skills = []
        for s in selected_skills:
            if s == "PostgreSQL" and rng.random() < 0.5:
                display_skills.append("Postgres")
            elif s == "Power BI" and rng.random() < 0.4:
                display_skills.append("PowerBI")
            elif s == "JavaScript" and rng.random() < 0.4:
                display_skills.append("JS")
            else:
                display_skills.append(s)

        description = (
            f"{company} is hiring a {title} in {where}. "
            f"You will collaborate with cross-functional teams using "
            f"{', '.join(display_skills)}. "
            f"Strong experience delivering measurable business outcomes required."
            f"{salary_snippet}"
        )

        job_id = hashlib.sha1(f"{cc}|{what}|{where}|{i}|{seed_suffix}".encode()).hexdigest()[:12]
        results.append(
            {
                "id": f"fx-{job_id}",
                "title": title,
                "company": {"display_name": company},
                "location": {"display_name": where},
                "description": description,
                "created": created_at,
                "redirect_url": f"https://example.com/mock-jobs/fx-{job_id}",
                "salary_min": salary_min,
                "salary_max": salary_max,
                "salary_is_predicted": "0",
                "_source": "mock_fixture",
                "_currency": currency,
                "_country": cc,
            }
        )

    # Inject 2 intentional duplicates when count >= 10 to verify deduplication end-to-end
    if count >= 10:
        results.append(dict(results[0]))
        dup = dict(results[1])
        dup["id"] = f"fx-dup-{job_id}"
        results.append(dup)

    return results
