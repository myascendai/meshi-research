"""Recompute every number in the post "Can you trust your LLM graders?" from data/.

python3 -I scripts/reproduce_metrics.py      (stdlib only, no network, no spend)

The bootstrap uses the same seed (20261116), the same resampling loop and the same row order as the
original analysis, so the 95% interval reproduces exactly. Exit code 0 means every check matched.
"""
import csv, json, random, sys
from collections import Counter
from pathlib import Path

D = Path(__file__).resolve().parent.parent / "data"
rd = lambda f: list(csv.DictReader(open(D / f)))
ov, p1, p2 = rd("overlap_pairs.csv"), rd("panel1_pool.csv"), rd("panel2_pool.csv")
base = json.loads((D / "baseline_top50.json").read_text())
CAT = ("strong", "plausible", "poor")
good = lambda v: v in ("strong", "plausible")
b = lambda v: "good" if good(v) else "poor"
fails = 0


def check(name, got, want, ok=None):
    global fails
    ok = got == want if ok is None else ok
    fails += not ok
    print(f"{'ok ' if ok else 'FAIL'} {name}: recomputed {got} | published {want}")


def majority(vs):  # 2+ of 3 agree; a three-way split counts as plausible
    return next((c for c in CAT if vs.count(c) >= 2), "plausible")


def votes(r, prefix=""):
    return [r[f"{prefix}grader_{k}"] for k in (1, 2, 3)]


for r in p1 + p2:
    assert r["majority"] == majority(votes(r))
for r in ov:
    assert r["p1_majority"] == majority(votes(r, "p1_")) and r["p2_majority"] == majority(votes(r, "p2_"))


def fleiss(items, n=3):
    N = len(items)
    p = [sum(it.count(c) for it in items) / (N * n) for c in CAT]
    P = sum(sum(it.count(c) * (it.count(c) - 1) for c in CAT) / (n * (n - 1)) for it in items) / N
    pe = sum(x * x for x in p)
    return (P - pe) / (1 - pe)


def cohen(xs):
    n = len(xs)
    po = sum(a == c for a, c in xs) / n
    ca, cb = Counter(a for a, _ in xs), Counter(c for _, c in xs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return po, pe, (po - pe) / (1 - pe)


# ---- setup ----
check("goals", len({r["goal_id"] for r in p1}), 10)
gate = {}
for g in sorted({r["goal_id"] for r in p1}):
    rows = [r for r in p1 if r["goal_id"] == g]
    gate[g] = all(good(r["majority"]) for r in rows if r["planted"] == "planted_good") and \
        all(r["majority"] == "poor" for r in rows if r["planted"] == "planted_poor")
check("Panel 1: goals passing the planted-control gate", sum(gate.values()), 9)
# Panel 2 gate: every grader rates every planted good control good, with both benefit flags true.
ctrl_ok = lambda r: all(good(r[f"grader_{k}"]) and r[f"member_benefit_{k}"] == "true"
                        and r[f"candidate_benefit_{k}"] == "true" for k in (1, 2, 3))
gate2 = {g: all(ctrl_ok(r) for r in p2 if r["goal_id"] == g and r["planted"] == "planted_good") for g in gate}
check("Panel 2: goals passing its own control gate (internal record, not in the post)", sum(gate2.values()), 9)

# ---- within-panel Fleiss kappa ----
check("Panel 1 Fleiss kappa (all 560 rated pairs)", round(fleiss([votes(r) for r in p1]), 2), 0.60)
check("Panel 2 Fleiss kappa (all 910 rated pairs)", round(fleiss([votes(r) for r in p2]), 2), 0.70)

# ---- cross-panel ----
check("overlapping candidate-goal pairs", len(ov), 520)
bp = [(b(r["p1_majority"]), b(r["p2_majority"])) for r in ov]
cm = Counter(bp)
check("both good", cm["good", "good"], 211)
check("P1 good / P2 poor", cm["good", "poor"], 6)
check("P1 poor / P2 good", cm["poor", "good"], 221)
check("both poor", cm["poor", "poor"], 82)
check("pairs Panel 1 rated poor", cm["poor", "good"] + cm["poor", "poor"], 303)
check("Panel 1 share good", f"{100 * (cm['good', 'good'] + cm['good', 'poor']) / 520:.0f}%", "42%")
check("Panel 2 share good", f"{100 * (cm['good', 'good'] + cm['poor', 'good']) / 520:.0f}%", "83%")
po, pe, k = cohen(bp)
check("observed binary agreement", f"{100 * po:.1f}%", "56.3%")
check("chance binary agreement", f"{100 * pe:.1f}%", "44.5%")
rng, ks = random.Random(20261116), []
for _ in range(10000):
    ks.append(cohen([bp[rng.randrange(len(bp))] for _ in bp])[2])
ks.sort()
ci = (round(ks[250], 2), round(ks[9750], 2))
check("cross-panel Cohen kappa", round(k, 2), 0.21)
check("95% bootstrap interval (10,000 resamples)", ci, (0.16, 0.27))
po3, pe3, k3 = cohen([(r["p1_majority"], r["p2_majority"]) for r in ov])
check("3-class observed agreement", f"{100 * po3:.1f}%", "43.8%")
check("3-class chance agreement", f"{100 * pe3:.1f}%", "27.8%")
check("3-class kappa", round(k3, 2), 0.22)

# ---- random top ten under each panel's labels ----
lab1 = {(r["goal_id"], r["cand_id"]): r["majority"] for r in p1}
lab2 = {(r["goal_id"], r["cand_id"]): r["majority"] for r in p2}
S = [g for g in sorted(gate) if gate[g]]
rand = lambda lab: sum(10 * sum(good(lab[g, c]) for c in base[g]) / 50 for g in S)
check("random top ten under Panel 2 (of 90)", round(rand(lab2)), 74)
check("random top ten under Panel 1 (of 90)", round(rand(lab1)), 37)

# ---- second panel's larger pool ----
check("Panel 2 pool larger than Panel 1 pool", len(p2) > len(p1), True)
print(f"\n{'ALL CHECKS PASSED' if not fails else f'{fails} CHECK(S) FAILED'}")
sys.exit(1 if fails else 0)
