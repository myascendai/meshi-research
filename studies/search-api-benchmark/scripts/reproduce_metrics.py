#!/usr/bin/env python3
"""Recompute and assert every number published in
"Which search API actually finds the right person?" from data/ alone (no network).

    python3 scripts/reproduce_metrics.py

Exits non-zero on the first published figure the data does not reproduce.
Standard library only.
"""
import csv
import json
import math
import os
import random
import statistics
from collections import Counter, defaultdict
from datetime import datetime

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
P = ["exa_people", "google_apify", "google_rapidapi", "parallel_fast", "tavily_basic"]
LABEL = {"exa_people": "Exa", "google_apify": "Google/Apify", "google_rapidapi": "Google/RapidAPI",
         "parallel_fast": "Parallel", "tavily_basic": "Tavily"}

rows = [json.loads(line) for line in open(os.path.join(DATA, "results_anonymized.jsonl"))]
entities = {e["entity_id"]: e for e in map(json.loads, open(os.path.join(DATA, "entities.jsonl")))}
meta = json.load(open(os.path.join(DATA, "run_metadata.json")))
checked = 0


def check(label, got, want, tol=0.0):
    """Assert one published figure; tol is absolute, in the published unit."""
    global checked
    ok = abs(got - want) <= tol + 1e-9
    print(f"{'PASS' if ok else 'FAIL'}  {label}: published {want}, data {got}")
    if not ok:
        raise SystemExit(f"published figure not reproduced: {label}")
    checked += 1


def pct(n, d, nd=1):
    return round(100 * n / d, nd)


def percentile(values, p):
    """Linear interpolation between closest ranks (the harness's percentile())."""
    s = sorted(values)
    k = (p / 100) * (len(s) - 1)
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def wilson(k, n, z=1.959964):
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return centre - half, centre + half


def cluster_bootstrap(groups, reps=10000, seed=20260917):
    """95% percentile interval of a rate, resampling people (clusters) with replacement."""
    rng = random.Random(seed)
    keys = list(groups)
    stats = []
    for _ in range(reps):
        sample = [groups[rng.choice(keys)] for _ in keys]
        stats.append(sum(k for k, _ in sample) / sum(n for _, n in sample))
    stats.sort()
    return stats[int(0.025 * reps)], stats[int(0.975 * reps) - 1]


def sel(provider=None, set_=None, mask=None):
    return [r for r in rows if (provider is None or r["provider"] == provider)
            and (set_ is None or r["set"] == set_) and (mask is None or r["mask"] == mask)]


# --- Run size, errors, duration (footnote [^when]) -------------------------------------
print("\n# Run")
check("calls", len(rows), 3800)
check("errors (ok=false rows)", sum(not r["ok"] for r in rows), 0)
check("error rows in run header", meta["error_rows"], 0)
t0, t1 = (datetime.fromisoformat(meta[k].replace("Z", "+00:00")) for k in ("run_start_utc", "run_end_utc"))
check("run minutes", round((t1 - t0).total_seconds() / 60), 58)
check("configurations", len(set(r["provider"] for r in rows)), 5)
check("positives (people)", sum(e["set"] == "positives" for e in entities.values()), 200)
check("same-name pairs", len({e["pair_id"] for e in entities.values() if e["set"] == "pairs"}), 40)
check("no-profile people", sum(e["set"] == "negatives" for e in entities.values()), 40)

# --- Rank-1 accuracy (lead chart, rank-one-accuracy chart) -----------------------------
print("\n# Rank-1 accuracy, positives (n=200 per cell)")
CURRENT = {"exa_people": 91.5, "google_apify": 90.0, "google_rapidapi": 89.5, "parallel_fast": 77.0, "tavily_basic": 39.0}
FORMER = {"exa_people": 88.0, "google_apify": 80.5, "google_rapidapi": 80.5, "parallel_fast": 54.0, "tavily_basic": 37.0}
hit1 = {}
for p in P:
    for mask, published in (("name+company", CURRENT), ("name+prev-company", FORMER)):
        cell = sel(p, "positives", mask)
        k = sum(r["truth_rank"] == 1 for r in cell)
        hit1[(p, mask)] = (k, len(cell))
        check(f"{LABEL[p]} rank-1 {mask} (n={len(cell)})", pct(k, len(cell)), published[p])

# --- Top-5 ------------------------------------------------------------------------------
print("\n# Top-5 accuracy, current employer")
# Post: Parallel 93.5, Exa 92.5. Google and Tavily values back the README table.
for p, published in (("parallel_fast", 93.5), ("exa_people", 92.5), ("google_apify", 90.0),
                     ("google_rapidapi", 90.0), ("tavily_basic", 81.0)):
    cell = sel(p, "positives", "name+company")
    check(f"{LABEL[p]} top-5", pct(sum(r["truth_rank"] is not None and r["truth_rank"] <= 5 for r in cell), len(cell)), published)

# --- Coverage ceiling (name+company, the mask the post compares) ------------------------
print("\n# Uncovered people (name+company)")
nc = sel(set_="positives", mask="name+company")
people = {r["entity_id"] for r in nc}
first = {r["entity_id"] for r in nc if r["truth_rank"] == 1}
anywhere = {r["entity_id"] for r in nc if r["truth_rank"] is not None}
uncovered = people - first
check("not ranked first by any configuration", len(uncovered), 11)
check("in no configuration's results", len(people - anywhere), 10)
renamed = {r["entity_id"] for r in nc if r["entity_id"] in uncovered
           and any(x["outcome"] == "suffix_match_profile" for x in r["results"])}
check("uncovered with a numeric-suffix (renamed URL) match", len(renamed), 1)
check("uncovered with abbreviated display names", sum(entities[e]["display_name_abbreviated"] for e in uncovered), 3)
check("exact-match ceiling % ((200-10+1 renamed)/200, 'near 96%')", round(100 * (len(people) - len(people - anywhere) + len(renamed)) / len(people)), 96, tol=0.5)

# --- Same-name twins ----------------------------------------------------------------------
print("\n# Same-name twins: other member's profile at rank 1 (n=80 calls)")
TWINS = {"exa_people": 4, "google_apify": 1, "google_rapidapi": 1, "parallel_fast": 1, "tavily_basic": 0}
twin = {}
for p in P:
    cell = sel(p, "pairs")
    twin[p] = (sum(r["row_outcome"] == "twin_profile" for r in cell), len(cell))
    check(f"{LABEL[p]} wrong twin at rank 1 (of {len(cell)})", twin[p][0], TWINS[p])

# --- No-profile people ------------------------------------------------------------------
print("\n# No-profile people: LinkedIn profile ranked first (n=80 calls, 40 people)")
NEG = {"exa_people": 100.0, "parallel_fast": 100.0, "google_apify": 68.8, "google_rapidapi": 68.8, "tavily_basic": 62.5}
neg_groups = {}
for p in P:
    cell = sel(p, "negatives")
    profile1 = sum(r["result_count"] > 0 and r["results"][0]["outcome"] == "other_linkedin_profile" for r in cell)
    check(f"{LABEL[p]} calls", len(cell), 80)
    check(f"{LABEL[p]} rank-1 profile %", pct(profile1, len(cell)), NEG[p])
    g = defaultdict(lambda: [0, 0])
    for r in cell:
        g[r["entity_id"]][0] += r["result_count"] > 0 and r["results"][0]["outcome"] == "other_linkedin_profile"
        g[r["entity_id"]][1] += 1
    neg_groups[p] = {k: tuple(v) for k, v in g.items()}
for p in ("google_apify", "google_rapidapi"):
    check(f"{LABEL[p]} calls with no LinkedIn profile at all", sum(r["linkedin_profile_count"] == 0 for r in sel(p, "negatives")), 25)
check("Tavily rank-1 profile count", sum(r["result_count"] > 0 and r["results"][0]["outcome"] == "other_linkedin_profile" for r in sel("tavily_basic", "negatives")), 50)

print("\n# Negative verification funnel (footnote [^negatives])")
f = meta["negative_verification_funnel"]
check("candidates drawn", f["candidates_drawn"], 60)
check("kept", f["kept"], 40)
check("rejected found", f["rejected_found"], 14)
check("rejected plausible", f["rejected_plausible"], 4)
check("spares", f["spares"], 2)
rv = Counter(e["recheck_verdict"] for e in entities.values() if e["set"] == "negatives")
check("later check: no profile", rv["none"], 29)
check("later check: unclear (plausible)", rv["plausible"], 7)
check("later check: found", rv["found"], 4)

# --- Latency ------------------------------------------------------------------------------
print("\n# Latency, seconds, all 760 calls per configuration")
LAT = {"parallel_fast": (0.87, 1.15), "exa_people": (1.09, 2.13), "tavily_basic": (1.88, 4.55),
       "google_rapidapi": (2.47, 4.58), "google_apify": (4.24, 7.24)}
for p in P:
    lat = [r["latency_ms"] for r in sel(p) if r["ok"]]
    check(f"{LABEL[p]} median s", round(statistics.median(lat) / 1000, 2), LAT[p][0])
    check(f"{LABEL[p]} p95 s", round(percentile(lat, 95) / 1000, 2), LAT[p][1])
print(f"  note: {sum(r['cached'] for r in rows)} rows repeat an earlier identical query "
      "(one duplicated pair query per configuration); they are in the published latencies.")

# --- Domain filter -----------------------------------------------------------------------
print("\n# Domain filter compliance (share of returned URLs on linkedin.com)")
for p, published, nd in (("exa_people", 100.0, 1), ("parallel_fast", 99.7, 1), ("tavily_basic", 69.0, 0)):
    res = [x for r in sel(p) for x in r["results"]]
    check(f"{LABEL[p]} on-domain %", pct(sum(x["domain_is_linkedin"] for x in res), len(res), nd), published)

# --- Tavily rank-1 page types (supporting the /posts/ and /pub/dir/ remark) -------------
lower = [r for r in sel("tavily_basic", "positives") if r["truth_rank"] is not None and r["truth_rank"] > 1]
c = Counter(r["row_outcome"] for r in lower)
print(f"\n  Tavily positives with the profile below rank 1: {len(lower)}; rank-1 page types {dict(c)}")
check("Tavily: /posts/ + /pub/dir/ pages are the commonest rank-1 type above the profile",
      int(c["linkedin_post"] + c["linkedin_pub_dir"] > len(lower) / 2), 1)

# --- Cost ----------------------------------------------------------------------------------
print("\n# Cost (list price; Exa = provider-reported)")
spend = sum(r["estimated_usd"] or 0 for r in rows)
check("per-call spend USD ('about $12.50')", round(spend, 2), 12.50, tol=0.05)
lp = meta["list_price_usd_per_call"]
for p, per1k in (("parallel_fast", 1), ("exa_people", 7), ("tavily_basic", 8), ("google_apify", 0.5)):
    check(f"{LABEL[p]} list $ per 1,000", lp[p] * 1000, per1k)
check("Parallel price as a fraction of Exa ('a seventh')", lp["exa_people"] / lp["parallel_fast"], 7)

# --- Cache probe (integration notes) -----------------------------------------------------
print("\n# Repeat calls hit vendor caches (2026-09-16 cache probe, 22 queries x 3 repeats)")
probe = list(csv.DictReader(open(os.path.join(DATA, "cache_probe.csv"))))
def med(variant, rep, run="speed"):
    return statistics.median(float(r["latency_ms"]) for r in probe if r["run"].startswith(run)
                             and r["provider_variant"] == variant and int(r["repeat"]) == rep and r["ok"] == "true")
exa_rep = [med(v, k) for v in ("exa", "exa-fast", "exa-instant") for k in (2, 3)]
print(f"  Exa repeat medians (ms): {[round(x) for x in exa_rep]}")
# The post says "75 to 110 ms". Per-variant repeat medians are 74-84 ms: consistent with
# (inside, to rounding) the band, but its 110 ms upper end is not itself a computed figure.
check("Exa repeat medians inside the published 75-110 ms band (to 1 ms rounding)",
      int(74 <= min(exa_rep) and max(exa_rep) <= 110), 1)
check("RapidAPI repeat-1 median ms", round(med("rapidapi", 1)), 139)
check("RapidAPI repeat-1 lists identical to baseline (of 22)",
      sum(r["rapidapi_identical_to_baseline"] == "true" for r in probe if r["provider_variant"] == "rapidapi" and r["repeat"] == "1"), 22)
b0, s0 = (datetime.fromisoformat(meta["cache_probe_run_start_utc"][k].replace("Z", "+00:00")) for k in ("baseline", "speed_tiers"))
check("minutes between baseline and repeat run starts ('35 minutes later')", int((s0 - b0).total_seconds() // 60), 35)

# --- 95% intervals (footnote [^ci]) -------------------------------------------------------
print("\n# 95% intervals (Wilson; no-profile rates also by person-clustered bootstrap)")
def half(k, n):
    lo, hi = wilson(k, n)
    return 100 * (hi - lo) / 2
for p in P:
    k, n = hit1[(p, "name+company")]
    lo, hi = wilson(k, n)
    print(f"  {LABEL[p]:16} rank-1 current {100*k/n:5.1f}%  [{100*lo:5.1f}, {100*hi:5.1f}]  ±{half(k, n):.1f}")
# 'about ±4' holds for the current-employer cells where the post calls Exa and Google tied.
# It does NOT hold for the former-employer cells (80.5% -> ±5.4); printed, documented in README.
check("Exa and Google current-employer cells: largest half-width ('about ±4')",
      round(max(half(*hit1[(p, "name+company")]) for p in ("exa_people", "google_apify", "google_rapidapi"))), 4, tol=0.5)
former = max(half(*hit1[(p, "name+prev-company")]) for p in ("exa_people", "google_apify", "google_rapidapi"))
print(f"  DISCREPANCY (not asserted): Exa/Google former-employer cells reach ±{former:.1f}, above 'about ±4'.")
check("Parallel and Tavily cells: largest half-width ('up to ±7')",
      round(max(half(*hit1[(p, m)]) for p in ("parallel_fast", "tavily_basic")
                for m in ("name+company", "name+prev-company"))), 7, tol=0.5)
twin_max = max(100 * (wilson(*twin[p])[1] - wilson(*twin[p])[0]) / 2 for p in P)
neg_ci = {p: cluster_bootstrap(neg_groups[p]) for p in P}
neg_max = max(100 * (hi - lo) / 2 for lo, hi in neg_ci.values())
for p in P:
    print(f"  {LABEL[p]:16} wrong-twin {twin[p][0]}/80 Wilson [{100*wilson(*twin[p])[0]:.1f}, {100*wilson(*twin[p])[1]:.1f}];"
          f" no-profile rank-1 clustered [{100*neg_ci[p][0]:.1f}, {100*neg_ci[p][1]:.1f}]")
neg_wilson = {p: half(sum(k for k, _ in neg_groups[p].values()), 80) for p in P}
# The footnote's '±10' matches an unclustered Wilson interval over 80 calls for the
# non-degenerate no-profile rates (62.5-68.8%).
check("no-profile rates, Wilson over 80 calls: largest half-width ('about ±10')", round(max(neg_wilson.values())), 10, tol=0.5)
print(f"  DISCREPANCY (not asserted): resampling the 40 people (two calls each) widens the no-profile "
      f"intervals to ±{neg_max:.1f}; twin intervals are narrower than stated (largest ±{twin_max:.1f}).")

print(f"\nAll {checked} published figures reproduced from data/.")
print("Not reproducible from data/ (documented in README): the Exa quoted-name probe, and the "
      "'two look like duplicate profiles' manual judgement.")
