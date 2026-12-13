"""Deterministic data normalization, deduplication, salary conversion, and relevance filtering."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any

from app.schemas.models import HiringRequest, JobPosting, SalaryPeriod

# Static approximate FX rates to normalize salaries into the requested currency.
# Clearly documented as approximate reference rates in report assumptions.
FX_TO_USD: dict[str, float] = {
    "USD": 1.0,
    "INR": 0.012,
    "GBP": 1.27,
    "EUR": 1.08,
    "CAD": 0.73,
    "AUD": 0.65,
    "SGD": 0.75,
}

# Reasonable annual salary bounds in USD equivalent to exclude junk/placeholder figures
MIN_VALID_ANNUAL_USD = 6_000.0
MAX_VALID_ANNUAL_USD = 1_500_000.0

_CORPORATE_SUFFIXES = re.compile(
    r"\b(inc|llc|ltd|limited|corp|corporation|pvt|private|plc|co|company|group|technologies|tech)\b\.?",
    re.IGNORECASE,
)
_WHITESPACE = re.compile(r"\s+")
_NON_ALNUM = re.compile(r"[^a-z0-9\s]")


def normalize_text(value: str) -> str:
    return _WHITESPACE.sub(" ", (value or "").strip())


def normalize_company(company: str) -> str:
    cleaned = _NON_ALNUM.sub(" ", (company or "").lower())
    cleaned = _CORPORATE_SUFFIXES.sub(" ", cleaned)
    cleaned = _WHITESPACE.sub(" ", cleaned).strip()
    return cleaned or "unknown"


def normalize_location(location: str) -> str:
    cleaned = _NON_ALNUM.sub(" ", (location or "").lower())
    return _WHITESPACE.sub(" ", cleaned).strip()


def normalize_title(title: str) -> str:
    cleaned = _NON_ALNUM.sub(" ", (title or "").lower())
    return _WHITESPACE.sub(" ", cleaned).strip()


def detect_salary_period(
    low: float | None,
    high: float | None,
    description: str = "",
    currency: str = "USD",
) -> SalaryPeriod:
    """Infer whether raw salary numbers are hourly, monthly, or annual."""
    val = low if low is not None else high
    if val is None or val <= 0:
        return "unknown"

    desc_low = (description or "").lower()
    if any(tok in desc_low for tok in ("per hour", "/hr", "/hour", "an hour", "hourly")):
        if val < 500:
            return "hourly"
    if any(tok in desc_low for tok in ("per month", "/mo", "/month", "a month", "monthly")):
        if val < 50_000:
            return "monthly"

    # Magnitude heuristics calibrated by currency
    usd_equiv = val * FX_TO_USD.get(currency.upper(), 1.0)
    if usd_equiv < 350:
        return "hourly"
    if usd_equiv < 12_000:
        return "monthly"
    return "annual"


def annualize_salary(value: float | None, period: SalaryPeriod) -> float | None:
    """Convert hourly (2080 hrs/yr) or monthly (12 mo/yr) pay to annual."""
    if value is None or value <= 0:
        return None
    if period == "hourly":
        return value * 2080.0
    if period == "monthly":
        return value * 12.0
    if period == "annual":
        return value
    return None


def convert_currency(amount: float | None, from_currency: str, to_currency: str) -> float | None:
    """Convert an amount between supported ISO currencies using static reference rates."""
    if amount is None:
        return None
    src = from_currency.upper()
    dst = to_currency.upper()
    if src == dst:
        return round(amount, 2)
    src_rate = FX_TO_USD.get(src)
    dst_rate = FX_TO_USD.get(dst)
    if not src_rate or not dst_rate:
        return round(amount, 2)
    usd_amount = amount * src_rate
    return round(usd_amount / dst_rate, 2)


def is_salary_valid_annual(amount: float | None, currency: str) -> bool:
    if amount is None or amount <= 0:
        return False
    usd_equiv = amount * FX_TO_USD.get(currency.upper(), 1.0)
    return MIN_VALID_ANNUAL_USD <= usd_equiv <= MAX_VALID_ANNUAL_USD


def parse_iso_date(value: str | None) -> str | None:
    """Validate and normalize posting timestamps to ISO-8601 UTC."""
    if not value:
        return None
    raw = str(value).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        # Reject absurd future dates (> 2 days ahead)
        if (dt - now).days > 2:
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def compute_relevance_score(title: str, description: str, request: HiringRequest) -> float:
    """Score how closely a posting matches the target hiring request (0.0 to 1.0)."""
    title_low = normalize_title(title)
    desc_low = (description or "").lower()
    role_tokens = [t for t in normalize_title(request.role).split() if len(t) > 1]
    if not role_tokens:
        return 1.0

    title_hits = sum(1 for tok in role_tokens if tok in title_low)
    desc_hits = sum(1 for tok in role_tokens if tok in desc_low)
    score = (0.75 * (title_hits / len(role_tokens))) + (0.25 * (desc_hits / len(role_tokens)))

    # Small boost for matching required skills
    if request.required_skills:
        skill_hits = sum(
            1 for s in request.required_skills if s.lower() in desc_low or s.lower() in title_low
        )
        score += 0.15 * (skill_hits / len(request.required_skills))

    return round(min(1.0, score), 3)


def description_fingerprint(description: str) -> str:
    """Create a stable fingerprint for near-identical descriptions."""
    norm = _NON_ALNUM.sub(" ", (description or "").lower())
    norm = _WHITESPACE.sub(" ", norm).strip()[:300]
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def clean_and_dedupe_postings(
    raw_postings: list[dict[str, Any]],
    request: HiringRequest,
    min_relevance: float = 0.2,
) -> tuple[list[JobPosting], int, int]:
    """Normalize, deduplicate, and relevance-filter raw Adzuna/fixture postings.

    Deduplication precedence:
    1. Exact source_id match.
    2. Normalized (company, title, location) tuple.
    3. Description fingerprint fallback (when description >= 40 chars).

    Returns:
        Tuple of (cleaned_postings, duplicates_removed, irrelevant_filtered).
    """
    target_currency = request.currency.upper()
    seen_source_ids: set[str] = set()
    seen_meta_keys: set[str] = set()
    seen_desc_fps: set[str] = set()

    cleaned: list[JobPosting] = []
    by_source_id: dict[str, JobPosting] = {}
    by_meta_key: dict[str, JobPosting] = {}
    by_desc_fp: dict[str, JobPosting] = {}
    duplicates_removed = 0
    irrelevant_filtered = 0

    for idx, raw in enumerate(raw_postings):
        source = str(raw.get("_source") or "adzuna")
        source_id = str(raw.get("id") or f"unknown-{idx}")
        title = normalize_text(str(raw.get("title") or ""))
        if not title:
            irrelevant_filtered += 1
            continue

        company_raw = raw.get("company")
        if isinstance(company_raw, dict):
            company = normalize_text(str(company_raw.get("display_name") or "Unknown Employer"))
        else:
            company = normalize_text(str(company_raw or "Unknown Employer"))

        loc_raw = raw.get("location")
        if isinstance(loc_raw, dict):
            location = normalize_text(str(loc_raw.get("display_name") or request.location))
        else:
            location = normalize_text(str(loc_raw or request.location))

        description = normalize_text(str(raw.get("description") or ""))
        url = str(raw.get("redirect_url") or raw.get("url") or "").strip()
        posted_at = parse_iso_date(raw.get("created") or raw.get("posted_at"))
        retrieved_at = parse_iso_date(raw.get("_retrieved_at"))
        provider_meta = raw.get("_provider_meta") if isinstance(raw.get("_provider_meta"), dict) else {}

        observation = {"source": source, "source_id": source_id, "url": url}

        # Deduplication checks (preserving cross-provider observations for traceability)
        meta_key = f"{normalize_company(company)}|{normalize_title(title)}|{normalize_location(location)}"
        desc_fp = description_fingerprint(description) if len(description) >= 40 else ""

        existing = (
            by_source_id.get(source_id)
            or by_meta_key.get(meta_key)
            or (by_desc_fp.get(desc_fp) if desc_fp else None)
        )
        if existing is not None:
            duplicates_removed += 1
            if observation not in existing.source_observations:
                existing.source_observations.append(observation)
            if not existing.url and url:
                existing.url = url
            continue

        # Relevance check
        relevance = compute_relevance_score(title, description, request)
        if relevance < min_relevance:
            irrelevant_filtered += 1
            continue

        seen_source_ids.add(source_id)
        seen_meta_keys.add(meta_key)
        if desc_fp:
            seen_desc_fps.add(desc_fp)

        # Salary extraction & normalization
        raw_min = raw.get("salary_min")
        raw_max = raw.get("salary_max")
        sal_min_raw = float(raw_min) if raw_min is not None and str(raw_min).strip() != "" else None
        sal_max_raw = float(raw_max) if raw_max is not None and str(raw_max).strip() != "" else None
        raw_currency = str(raw.get("_currency") or target_currency).upper()

        # Skip Adzuna predicted-only salaries so disclosed compensation remains accurate
        is_predicted = str(raw.get("salary_is_predicted") or "0") == "1"
        if is_predicted:
            sal_min_raw = None
            sal_max_raw = None

        period = detect_salary_period(sal_min_raw, sal_max_raw, description, raw_currency)
        ann_min = convert_currency(annualize_salary(sal_min_raw, period), raw_currency, target_currency)
        ann_max = convert_currency(annualize_salary(sal_max_raw, period), raw_currency, target_currency)

        # Validate bounds & swap if inverted
        if ann_min is not None and ann_max is not None and ann_min > ann_max:
            ann_min, ann_max = ann_max, ann_min
        if ann_min is not None and not is_salary_valid_annual(ann_min, target_currency):
            ann_min = None
        if ann_max is not None and not is_salary_valid_annual(ann_max, target_currency):
            ann_max = None

        salary_disclosed = ann_min is not None or ann_max is not None
        is_remote = bool(raw.get("_is_remote_hint")) or any(
            tok in f"{title} {location} {description}".lower()
            for tok in ("remote", "work from home", "wfh", "distributed")
        )
        skills_hint = [str(s) for s in (raw.get("_skills_hint") or []) if str(s).strip()]

        stable_id = hashlib.sha1(f"{source}:{source_id}".encode("utf-8")).hexdigest()[:12]
        posting = JobPosting(
            id=f"jp-{stable_id}",
            source_id=source_id,
            source=source,
            title=title,
            company=company,
            location=location,
            description=description,
            url=url,
            posted_at=posted_at,
            retrieved_at=retrieved_at,
            salary_min_raw=sal_min_raw,
            salary_max_raw=sal_max_raw,
            salary_period_raw=period,
            salary_currency_raw=raw_currency,
            salary_min_annual=ann_min,
            salary_max_annual=ann_max,
            salary_currency=target_currency,
            salary_disclosed=salary_disclosed,
            is_remote=is_remote,
            skills=skills_hint,
            relevance_score=relevance,
            dedupe_key=meta_key,
            source_metadata=provider_meta,
            source_observations=[observation],
        )
        cleaned.append(posting)
        by_source_id[source_id] = posting
        by_meta_key[meta_key] = posting
        if desc_fp:
            by_desc_fp[desc_fp] = posting

    return cleaned, duplicates_removed, irrelevant_filtered
