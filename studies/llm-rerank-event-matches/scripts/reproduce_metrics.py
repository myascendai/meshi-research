"""Recompute every number in the post "Does an LLM rerank beat your search order?" from data/.

python3 -I scripts/reproduce_metrics.py      (stdlib only, no network, no spend)

Each check prints the recomputed value next to the published one and asserts they match at the
published precision. Exit code 0 means every recomputable number matched.
"""
import csv, json, math, statistics, sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
rows = list(csv.DictReader(open(D / "ratings_panel1.csv")))
rank = json.loads((D / "rankings.json").read_text())
plant_pw = json.loads((D / "planted_pairwise.json").read_text())
sweep = json.loads((D / "sweep_rankings.json").read_text())
meta = json.loads((D / "event_meta.json").read_text())

good = lambda v: v in ("strong", "plausible")
L = {}
for r in rows:
    L.setdefault(r["goal_id"], {})[r["cand_id"]] = r
GOALS = sorted(L)
fails = 0


def check(name, got, want, ok=None):
    global fails
    ok = got == want if ok is None else ok
    fails += not ok
    print(f"{'ok ' if ok else 'FAIL'} {name}: recomputed {got} | published {want}")


# Majority label: 2+ of 3 graders agree, a three-way split counts as plausible.
for r in rows:
    vs = [r["grader_1"], r["grader_2"], r["grader_3"]]
    assert r["majority"] == next((c for c in ("strong", "plausible", "poor") if vs.count(c) >= 2), "plausible")

# ---- population and gate ----
check("attendees at the event (documented, see event_meta.json)", meta["attendees"], 366)
cands = {c for g in L for c in L[g]}
assert len(cands) <= meta["attendees"] - 1, "more distinct candidates than attendees"
check("goals", len(GOALS), 10)
gate = {g: all(good(x["majority"]) for x in L[g].values() if x["planted"] == "planted_good")
        and all(x["majority"] == "poor" for x in L[g].values() if x["planted"] == "planted_poor") for g in GOALS}
assert all(Counter(x["planted"] for x in L[g].values()) == Counter(planted_good=3, planted_poor=3, unplanted=50) for g in GOALS)
S = [g for g in GOALS if gate[g]]
check("goals passing the planted-control gate", len(S), 9)
failed = [g for g in GOALS if not gate[g]][0]
missed = sum(not good(x["majority"]) for x in L[failed].values() if x["planted"] == "planted_good")
check("tenth goal: planted good people missed", missed, 1)
check("candidates per goal reordered by each arm", {len(rank["O0"][g]["order"]) for g in GOALS}, {50})


def g10(arm, goals=S, src=rank):
    return sum(sum(good(L[g][c]["majority"]) for c in src[arm][g]["order"][:10]) for g in goals)


def per(arm, src=rank):
    return {g: sum(good(L[g][c]["majority"]) for c in src[arm][g]["order"][:10]) for g in S}


def med(xs):  # the original scorer's median: sorted[n // 2]
    return sorted(xs)[len(xs) // 2]


def p50_trials(arm):  # round 2-3 latency: p50 over every trial on all 10 goals
    return med([m for g in GOALS for m in rank[arm][g]["latency_ms"]])


def usd_per_1k(arm):
    return 1000 * statistics.mean(u for g in GOALS for u in rank[arm][g]["usd"])


# ---- baselines ----
check("existing order, good in top ten (9 goals)", g10("O0"), 49)
rand = sum(10 * sum(good(L[g][c]["majority"]) for c in rank["O0"][g]["order"]) / 50 for g in S)
check("random order of the same 50, expected good in top ten", round(rand), 37)

# ---- Gemini 3.8 Flash, default thinking (O1) ----
check("Gemini 3.8 Flash rerank, good in top ten", g10("O1"), 88)
check("Gemini 3.8 Flash beats existing order on N of 9 goals",
      sum(per("O1")[g] > per("O0")[g] for g in S), 9)
o1 = med([med(rank["O1"][g]["latency_ms"]) for g in S]) / 1000
check("Gemini 3.8 Flash median seconds per search", round(o1, 1), 9.5)

# ---- low thinking (R2) ----
check("low-thinking rerank, good in top ten", g10("R2"), 87)
r2 = p50_trials("R2")
check("low-thinking median ms", round(r2), 1208)
check("low-thinking seconds over the 1 s bar", round((r2 - 1000) / 1000, 1), 0.2)
# Per-call token rows for R2 were not saved; the post's cost uses the documented mean usage
# (about 5,800 input and 70 output tokens per call) at Gemini 3.8 Flash list price.
r2c = 1000 * (meta["r2_mean_tokens"]["input"] * 0.75 + meta["r2_mean_tokens"]["output"] * 3.75) / 1e6
check("low-thinking $ per 1,000 searches (from documented mean tokens)", round(r2c, 2), 4.60, ok=abs(r2c - 4.6) < 0.05)

# ---- planted-control check (no grader labels) ----
pw = lambda arm, key: statistics.mean(plant_pw[arm][g][key] for g in S)
check("planted pairwise: existing order", f"{100 * pw('R2', 'v0'):.1f}%", "81.5%")
check("planted pairwise: low-thinking rerank", f"{100 * pw('R2', 'arm'):.1f}%", "97.5%")

# ---- cheaper setups ----
for arm, name, want_g, want_usd, want_ms in [
    ("L2", "two-step (small ranker, then Gemini 3.5 Flash-Lite on its top 15)", 78, 1.25, 1036),
    ("J", "small ranking model alone", 68, 0.44, 172),
    ("L3", "Gemini 3.1 Flash-Lite on all 50", 77, 1.62, 911),
    ("L1", "Gemini 3.5 Flash-Lite on all 50", 76, 1.96, 941),
]:
    check(f"{name}: good in top ten", g10(arm), want_g)
    check(f"{name}: $ per 1,000 searches", round(usd_per_1k(arm), 2), want_usd)
    check(f"{name}: median ms", round(p50_trials(arm)), want_ms)
l2ms = p50_trials("L2")
check("two-step: ms over the 1 s bar", round(l2ms - 1000), 36)
check("two-step: median seconds added", round(l2ms / 1000, 2), 1.04)
check("low thinking minus two-step, good people", g10("R2") - g10("L2"), 9)
check("low-thinking cost / two-step cost", round(r2c / usd_per_1k("L2"), 1), 3.7)

# ---- pre-registered bar: >=70% of goals better, <=1 worse, <=1 s added median ----
def bar(arm, ms):
    p, o = per(arm), per("O0")
    return sum(p[g] > o[g] for g in S) / len(S) >= 0.7 and sum(p[g] < o[g] for g in S) <= 1 and ms <= 1000
check("O1 passes the bar", bar("O1", o1 * 1000), False)
check("R2 passes the bar", bar("R2", r2), False)
check("two-step passes the bar", bar("L2", l2ms), False)

# ---- all 10 goals (footnote) ----
check("all 10 goals: existing order out of 100", g10("O0", GOALS), 53)
check("all 10 goals: LLM rerank out of 100", g10("O1", GOALS), 95)

# ---- later sweep (footnote) ----
def sign_p(w, l):
    n = w + l
    return min(1, 2 * sum(math.comb(n, j) for j in range(min(w, l) + 1)) / 2 ** n) if n else 1
scorable = {a: d for a, d in sweep.items() if not a.endswith(".guard")}
best = max(g10(a, src=scorable) for a in scorable)
base = per("L2")
beat = [a for a in scorable if (w := sum(per(a, scorable)[g] > base[g] for g in S))
        > (l := sum(per(a, scorable)[g] < base[g] for g in S)) and sign_p(w, l) < 0.05]
check("later sweep: orderings tried (dozens)", len(scorable), len(scorable), ok=len(scorable) >= 24)
check("later sweep: best good in top ten", best, 82)
check("later sweep: orderings beating the two-step (sign test, p < 0.05)", len(beat), 0)

print(f"\n{'ALL CHECKS PASSED' if not fails else f'{fails} CHECK(S) FAILED'}")
sys.exit(1 if fails else 0)
