# Data schema

All files are anonymized derivatives of the private 2026-09-17 run. No names, profile URLs or
usernames, companies, titles, query text, emails or internal identifiers are included. Entity IDs
are assigned in sample order and carry no information about the person.

## `results_anonymized.jsonl` — one line per search call (3,800 lines)

| column | type | meaning |
| --- | --- | --- |
| `call_id` | string | `call_0001`..`call_3800`, in the order the run recorded calls (grouped by configuration). |
| `set` | string | `positives` (person has a known profile), `pairs` (same-name pair member), `negatives` (checked as having no profile). |
| `entity_id` | string | `pos_001`..`pos_200`, `pair_001_a`/`pair_001_b`..`pair_040_b`, `neg_001`..`neg_040`. Joins to `entities.jsonl`. |
| `mask` | string | Query variant: `name+company` (`"<name>" <current company>`), `name+title+company`, `name+prev-company` (`"<name>" <former company>`). Pairs use `name+company` only; negatives use `name+company` and `name+title+company`. |
| `provider` | string | `google_rapidapi`, `google_apify`, `exa_people`, `tavily_basic`, `parallel_fast` (see README for the exact request each sends). |
| `ok` | bool | The call returned a parseable 2xx response. All 3,800 are `true`. |
| `error_class` | string \| null | `http`, `timeout`, `malformed`, `unavailable`, `other`; null when `ok`. |
| `http_status` | int \| null | HTTP status of a failed call; null when `ok`. |
| `latency_ms` | float | Wall time around the single HTTP call, 0.1 ms resolution. |
| `cached` | bool | True when this configuration already received the identical query text earlier in the run (a vendor cache may answer it). 5 rows: one duplicated pair query per configuration. |
| `estimated_usd` | float \| null | Per-call cost: Exa's own `costDollars.total`; list price for Tavily, Parallel, Apify (Apify = $0.0005 x result pages); null for plan-priced RapidAPI. |
| `cost_basis` | string \| null | `provider` (vendor-reported), `list`, or null. |
| `result_count` | int | Number of results returned (requested 10). |
| `row_outcome` | string | Outcome of the rank-1 result (vocabulary below), or `empty` when `result_count` is 0. |
| `truth_rank` | int \| null | 1-based rank of the first `exact_match`; null when absent (always null for negatives). |
| `linkedin_profile_count` | int | Results whose URL is a `linkedin.com/in/<username>` profile. |
| `results` | array | Per-result `{rank, outcome, domain_is_linkedin}`. |

### Outcome vocabulary (per result, and `row_outcome`)

Classification is deterministic and was computed on the raw URLs before they were discarded.
Usernames are normalised: host `linkedin.com` or any subdomain, path `/in/<id>` or `/mwlite/in/<id>`,
id percent-decoded and lower-cased. No redirects followed, no fuzzy matching.

| outcome | meaning |
| --- | --- |
| `exact_match` | Profile username equals the person's stored username (the only "hit"). |
| `twin_profile` | Pairs only: the username of the *other* member of the same-name pair. |
| `suffix_match_profile` | A different username that ends in the same LinkedIn numeric suffix as the truth (e.g. a renamed URL). Scored as a miss, as published. |
| `other_linkedin_profile` | Any other `linkedin.com/in/` profile. For negatives, every profile is this. |
| `linkedin_post` | linkedin.com URL whose path contains `/posts/`. |
| `linkedin_pub_dir` | linkedin.com `/pub/dir/` name-directory page. |
| `linkedin_company` | linkedin.com `/company/`, `/school/` or `/showcase/` page. |
| `linkedin_other` | Any other linkedin.com page (`/pulse/`, localized paths, ...). |
| `non_linkedin_url` | Host is not linkedin.com (domain filter leak). |
| `empty` | `row_outcome` only: the call returned zero results. |

`domain_is_linkedin` is true for every outcome except `non_linkedin_url`.

## `entities.jsonl` — one line per person (320 lines)

| column | type | meaning |
| --- | --- | --- |
| `entity_id` | string | As above. |
| `set` | string | As above. |
| `pair_id` | string \| null | `pair_001`..`pair_040` for pair members. |
| `display_name_abbreviated` | bool \| null | Positives: the stored display name ends in a lone initial (e.g. "Jane D."), a LinkedIn privacy setting. |
| `has_previous_company` | bool \| null | Positives: a former employer was on file (all 200 are true). |
| `initial_verification` | string \| null | Negatives: verdict of the September verification pass (`none` for all 40 kept). |
| `recheck_verdict` | string \| null | Negatives: verdict of the later independent re-check (`none` 29, `plausible` 7, `found` 4). The benchmark itself used all 40. |

## `run_metadata.json`

Run start/end (UTC), configuration list, harness flags (`numResults` 10, `timeoutMs` 45000,
`vendorRpm` 60, `vendorConcurrency` 5), error-row count, list prices per call, the negative
verification funnel (60 drawn, 42 `none`, 40 kept, 2 spares, 14 `found` + 4 `plausible` rejected),
and the start times of the two cache-probe runs.

## `cache_probe.csv` — repeat-call latency (1,122 rows)

From two earlier general-web runs on 2026-09-16 (not person lookups): a baseline (each query once)
and a speed-tier run 35 minutes later (each query three times). Query text is replaced by
`q_01`..`q_22`. Supports only the post's caching note.

| column | meaning |
| --- | --- |
| `run` | `baseline_2026-09-16T20:17Z` or `speed_tiers_2026-09-16T20:53Z`. |
| `provider_variant` | Harness variant id (`exa`, `exa-fast`, `tavily-ultra-fast`, `rapidapi`, ...). |
| `query_id` | `q_01`..`q_22`. |
| `repeat` | 1..3 (baseline rows are 1). |
| `ok` | Call succeeded. Tavily `basic`/`advanced` repeats were mostly rate-limited (HTTP 429) on a dev key. |
| `latency_ms` | Wall time of the call. |
| `result_count` | Results returned. |
| `rapidapi_identical_to_baseline` | RapidAPI speed-tier rows: the ordered result URLs equal the baseline's for that query. Empty otherwise. |

## `synthetic_sample.json`

Fictional input for `scripts/run_benchmark.ts`. Shape: `positives[]` and `negatives[]` of
`{id, name, title, company, previous_company, linkedin_username}` (negatives omit the last two),
and `pairs[]` of `{id, name, members: [{company, linkedin_username}, {...}]}`.
