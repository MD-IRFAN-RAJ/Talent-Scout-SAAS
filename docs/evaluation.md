# Evaluation Methodology & Dataset

Talent Market Scout evaluates quality along four deterministic and LLM-facing dimensions without requiring paid API calls in CI:

1. **Extraction & Synonym Accuracy:** Verifies variants (`Postgres` / `PostgreSQL` / `psql`, `PowerBI` / `Power BI`, `JS` / `JavaScript`) collapse into canonical names and are counted at most once per posting.
2. **Relevance Filtering:** Verifies unrelated roles (e.g., `"Executive Pastry Chef"` inside a `"Data Analyst"` search) are filtered out prior to analytics.
3. **Numerical Consistency:** Verifies global median and IQR on skewed >200-posting multi-batch inputs equal `numpy.median` / `numpy.percentile` on raw merged observations (never averaging batch medians).
4. **Evidence Coverage & Schema Validity:** Verifies every `MarketBrief` passes Pydantic validation, includes source URLs where present, and carries explicit confidence tags (`High` / `Medium` / `Low`) and exactly one hiring outlook (`Favourable` / `Competitive` / `Hard to fill`).

## Small Evaluation Cases

| Case | Input | Expected Behavior | Verification |
| --- | --- | --- | --- |
| E1: Clear request | `Data Analyst, Bangalore` | Skips clarification, pauses at plan approval, outputs brief | `test_clear_request_skips_clarification_and_completes` |
| E2: Ambiguous request | `Engineer, Texas` | Pauses with 1–3 clarifying questions, resumes cleanly, edits plan | `test_ambiguous_request_pauses_resumes_and_edits_plan` |
| E3: Duplicates | 5 raw rows (3 dupes + 1 irrelevant) | 1 unique relevant posting retained | `test_deduplication_by_source_meta_and_fingerprint` |
| E4: Salary normalization | Hourly, monthly, annual, missing | Correct annualization, no invented salaries | `test_salary_period_detection_and_conversion`, `test_missing_salary_handled_gracefully` |
| E5: Skill merging | Repeated variants in one description | Count = 1 per canonical skill | `test_skill_synonym_merging_counted_once` |
| E6: >200 postings | 230 skewed postings across 5 batches | Exact global median & `High` confidence | `test_global_median_not_average_of_batch_medians` |
| E7: Retry cap | Sparse role returning 2 postings | Stops at exactly 3 attempts (1 + 2 retries) | `test_bounded_search_retries_at_most_twice` |
| E8: API resilience | Mocked HTTP 429 & timeout | Retries on 429; raises clean `AdzunaClientError` on timeout | `test_adzuna_client_retries_429_and_succeeds`, `test_adzuna_client_handles_timeout` |
