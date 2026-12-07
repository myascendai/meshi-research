# Which search API actually finds the right person?

Study package for the Meshi blog post
[Which search API actually finds the right person?](https://meshi.io/blog/which-search-api-finds-the-right-person)
(published 2026-09-16; run 2026-09-17 03:24–04:23 UTC).

Five search configurations were asked to find a specific person's LinkedIn profile from a name and an
employer. This folder holds the anonymized row-level results of all 3,800 calls, a standalone runner
that issues the same requests, and a script that recomputes and asserts every number in the post
from the data alone.

```
data/results_anonymized.jsonl   3,800 calls, one per line (schema: data/SCHEMA.md)
data/entities.jsonl             320 anonymized people (200 positives, 80 pair members, 40 negatives)
data/run_metadata.json          run window, flags, list prices, negative-verification funnel
data/cache_probe.csv            repeat-call latencies behind the post's caching note
data/synthetic_sample.json      fictional input for the runner
scripts/reproduce_metrics.py    recompute + assert every published figure (offline, stdlib only)
scripts/run_benchmark.ts        standalone runner (Node >= 22.18 or Deno; no dependencies)
```

## Reproduce the published numbers

```sh
python3 scripts/reproduce_metrics.py
```

Python 3.9+, no network, no packages. It prints `PASS`/`FAIL` per figure (81 assertions) and exits
non-zero if any published figure is not reproduced. Intervals marked `DISCREPANCY` are printed, not
asserted (see Caveats).

## Run the benchmark yourself

```sh
node scripts/run_benchmark.ts --self-test                                  # offline, stubbed vendors
node scripts/run_benchmark.ts --input data/synthetic_sample.json --dry-run # print the planned queries
EXA_API_KEY=... PARALLEL_API_KEY=... \
  node scripts/run_benchmark.ts --input data/synthetic_sample.json --out results.jsonl
```

Keys are read only from `RAPIDAPI_KEY`, `APIFY_API_TOKEN`, `EXA_API_KEY`, `TAVILY_API_KEY`,
`PARALLEL_API_KEY`; a configuration without a key is skipped and reported. Options: `--providers
exa_people,parallel_fast`, `--num-results 10`, `--timeout-ms 45000`, `--vendor-rpm 60`,
`--keep-urls` (keep raw URLs in your own output; off by default). Each call is appended to the output
file as it completes, in the schema of `results_anonymized.jsonl`, so `reproduce_metrics.py`'s
functions apply to your own runs. Deno: `deno run --allow-read --allow-write --allow-env --allow-net
scripts/run_benchmark.ts ...`.

The synthetic sample's people and usernames are invented, so a live run on it exercises the pipeline
but scores misses. To benchmark properly, supply people whose profile usernames you know.

The runner is a dependency-free port of the harness used for the run: same masks, name cleaning,
request bodies, scoring and per-vendor pacing. Simplifications: it drops the original's provider
registry, report renderer and git/sample bookkeeping, and runs all configurations concurrently
(the original capped concurrent vendors at 5, which equals the number of configurations).

## Method

**Test sets** (drawn 2026-09-16 with a fixed seed from Meshi's own records; not published):

| set | size | calls per configuration | truth |
| --- | --- | --- | --- |
| positives | 200 people with a LinkedIn profile on file, observed within 90 days, ≥ 2 positions | 600 (3 masks) | stored profile username |
| pairs | 40 pairs of different people sharing a display name, each with a current company | 80 (both members, `name+company`) | own username; the twin's username is a "wrong twin" |
| negatives | 40 people checked as having no LinkedIn profile | 80 (`name+company`, `name+title+company`) | none: any profile is a wrong person |

5 configurations × (600 + 80 + 80) = 3,800 calls.

**Query masks.** `name+company`: `"<Full Name>" <Current company>`; `name+title+company`:
`"<Full Name>" <Title> <Current company>`; `name+prev-company`: `"<Full Name>" <Former company>`
(first earlier position at a different company). Names are cleaned of credentials, parentheses and
emoji (`"Jane Doe, MBA"` → `Jane Doe`). The same text goes to every configuration; only the LinkedIn
scoping differs.

**Configurations** (10 results requested, 45 s timeout):

| id | vendor / endpoint | LinkedIn scoping | list price (Sept 2026) |
| --- | --- | --- | --- |
| `google_rapidapi` | Google SERP via RapidAPI `google-search116` (GET `/?query=`) | `<query> site:linkedin.com/in` | monthly plan |
| `google_apify` | Google SERP via Apify actor `scraperlink/google-search-results-serp-scraper`, `run-sync-get-dataset-items` | `keyword: "<query> site:linkedin.com/in"`, `limit: "10"`, `include_merged: false`, `country: "US"` | $0.50 / 1k (per result page) |
| `exa_people` | Exa `POST /search`, `type: "auto"` | `category: "people"`, `includeDomains: ["linkedin.com"]`; quotes stripped from the query | $7 / 1k |
| `parallel_fast` | Parallel `POST /v1/search`, `mode: "fast"` | `source_policy.include_domains: ["linkedin.com"]`, `objective: "Find the LinkedIn profile of <query>"`, `search_queries: [<query>]` | $1 / 1k |
| `tavily_basic` | Tavily `POST /search`, `search_depth: "basic"` | `include_domains: ["linkedin.com"]` | $8 / 1k |

**Pacing.** Configurations ran concurrently; calls within one were strictly sequential with at most
one call start per second. Each query was new to the configuration (except one duplicated pair query
per configuration, flagged `cached`), so latencies are cold first calls.

**Scoring** (deterministic, no model in the loop). A hit is an exact, normalised match of the
`linkedin.com/in/<username>` path against the stored username: decoded, lower-cased, any
linkedin.com subdomain; no redirect resolution, no fuzzy matching. Rank-1 / top-5 accuracy use every
call as the denominator. "Wrong twin at rank 1" = the rank-1 username is the other pair member's.
"Ranked a profile first" for negatives = the rank-1 result is any `linkedin.com/in/` profile. Domain
compliance = share of all returned URLs on linkedin.com. Latency = median and p95 (linear
interpolation) of wall time around the HTTP call, over all 760 calls per configuration.

**Anonymization.** Before export every returned URL was classified (outcome vocabulary in
`data/SCHEMA.md`) against the private truth, then discarded together with names, companies, titles,
query text and usernames. The export re-derived each row's truth rank from the raw URLs and asserted
equality with the harness's own score for all 3,800 rows.

## Results (as published; all reproduced by `reproduce_metrics.py`)

| configuration | rank-1, current employer | rank-1, former employer | top-5, current | wrong twin @1 (of 80) | no-profile: profile ranked first (of 80) | median / p95 s | on linkedin.com |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Exa | 91.5% | 88.0% | 92.5% | 4 | 100% | 1.09 / 2.13 | 100% |
| Google via Apify | 90.0% | 80.5% | 90.0% | 1 | 68.8% (25 with no profile) | 4.24 / 7.24 | 100% |
| Google via RapidAPI | 89.5% | 80.5% | 90.0% | 1 | 68.8% (25 with no profile) | 2.47 / 4.58 | 100% |
| Parallel | 77.0% | 54.0% | 93.5% | 1 | 100% | 0.87 / 1.15 | 99.7% |
| Tavily | 39.0% | 37.0% | 81.0% | 0 | 62.5% (50) | 1.88 / 4.55 | 69% |

Coverage, `name+company`: 11 of 200 people were ranked first by no configuration and 10 appeared in
no configuration's results. Of the 11, three have abbreviated display names in LinkedIn's data and
one renamed their profile URL (same numeric suffix; `suffix_match_profile`), giving a ceiling for
exact matching of about 96% ((190 + 1) / 200).

Cost: about $12.54 in per-call charges at list prices (Exa's figure is the one it reported),
excluding the RapidAPI plan.

## Caveats

- **The no-profile set is a verification set, not a census.** 60 candidates with no profile on file
  were each checked once by an independent AI verifier using one general web search engine (up to
  four queries). 42 came back `none`; 40 were kept and 2 held as spares; 14 `found` and 4
  `plausible` were rejected. "None" does not prove no profile exists. A later independent re-check
  of the 40 (`entities.jsonl`, `recheck_verdict`) confirmed 29 with no profile, judged 7 unclear and
  found a profile for 4, so rates on that subset differ from the table. The published rates use all
  40 people; read them as retrieval results on this verification set. The 80 calls per configuration
  are clustered over 40 people (two masks each).
- **The positives are a ceiling.** They are mostly event-industry professionals whose profiles Meshi
  already holds, and each query's company comes from the profile the engines index. Real lookups
  carry noisier facts.
- **Exact matching misses renamed profiles.** A secondary numeric-suffix match would have credited
  the one confirmed rename. The post's "two look like duplicate profiles" is a manual judgement on
  the raw URLs and cannot be recomputed from this anonymized data.
- **Confidence intervals.** The post's "about ±4 points" holds for the Exa and Google
  current-employer cells (Wilson 95%: ±3.9 to ±4.3), where the tie is claimed; their
  former-employer cells (80.5–88.0%) reach ±5.5. "Up to ±7" for Parallel and Tavily holds (max ±6.8).
  "About ±10" matches an unclustered Wilson interval over 80 calls for the no-profile rates
  (±10.0 to ±10.4 at 62.5–68.8%); resampling the 40 people instead widens these to about ±14, while the
  wrong-twin intervals are narrower (at most ±5.1). The script prints all of them.
- **Caching note.** The post's repeat-call figures come from two earlier general-web runs on
  2026-09-16 (`cache_probe.csv`), not from this run: Exa variants' repeat medians were 74–84 ms;
  RapidAPI answered first repeats in a median 139 ms with all 22 result lists identical to the
  baseline 35 minutes earlier. The post's "75 to 110 ms" band contains the Exa medians; its 110 ms
  upper end is not a single computed figure.
- **Exa quoted names.** The claim that a quoted name returns no Exa people results comes from manual
  probes on 2026-09-17 whose output was not kept; the run strips quotes for Exa, so it is not
  testable from this data. Re-check it with the runner (edit the Exa body) before relying on it.
- **Vendors change quickly.** These are one run's numbers from September 2026. Re-measure.

## Privacy

No contact details, messages or member content were sent to any vendor; queries carried only a name
plus title or company. This package contains no names, profile URLs or usernames, companies,
titles, query strings, emails or internal identifiers. The private source artifacts and the export
script that produced `data/` are retained offline and are not published.

## License

Code (`scripts/`): MIT (repository `LICENSE`). Data and documentation: CC BY 4.0 (`LICENSE-DATA`).
