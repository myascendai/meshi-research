"""Reproduce the paper's tables, contrasts, failure-mode counts and figures from the released data.

Usage (from the repository root):
    python3 analysis/reproduce.py      # prints and asserts every number; standard library only
Figures: python3 analysis/make_figures.py data/tables analysis/recompute_output.txt figures   (needs matplotlib)

Inputs: data/outcomes.csv (one graded row per planned main-panel workflow), data/generations.csv
(one parse record per main-panel generation, no model text) and data/tables/ (the study's stored
aggregate tables). Python 3.9+ standard library. No network or model calls.
"""
import csv, random
from collections import Counter, defaultdict

B = lambda v: None if v == "" else v == "True"
O = [dict(r, success=B(r["success"]), any_format_error=B(r["any_format_error"]), repetition=int(r["repetition"]))
     for r in csv.DictReader(open("data/outcomes.csv"))]
G = list(csv.DictReader(open("data/generations.csv")))
T = {p: list(csv.DictReader(open(f"data/tables/{p}"))) for p in
     ("original/aggregate.csv", "muse/aggregate.csv", "original/contrasts.csv", "muse/contrasts.csv")}
MODELS = {"luna": "GPT-6 Luna", "glm": "GLM-5.3", "muse": "Muse Spark 1.3 Contributor"}
CONDS = ("jj", "xj", "jx", "xx", "sj")
FAM = ("configuration", "fulfillment", "relational", "transaction")

# Table 1: successes / known outcomes, checked against the stored aggregate tables.
agg = {(r["model"], r["condition"]): r for p in ("original/aggregate.csv", "muse/aggregate.csv") for r in T[p] if r["phase"] == "heldout"}
print("## Table 1: successes / known outcomes")
for m in MODELS:
    cells = []
    for c in CONDS:
        rows = [r for r in O if r["model"] == m and r["condition"] == c]
        s, k = sum(r["success"] is True for r in rows), sum(r["status"] == "known" for r in rows)
        assert (s, k) == (int(agg[(m, c)]["success"]), int(agg[(m, c)]["known"])), (m, c)
        cells.append(f"{c} {s}/{k}")
    tot = [r for r in O if r["model"] == m]
    print(f"  {m}: " + ", ".join(cells) + f"; all {sum(r['success'] is True for r in tot)}/{sum(r['status'] == 'known' for r in tot)}")
print("  status counts:", dict(sorted(Counter((r["model"], r["status"]) for r in O).items())))

# Contrasts: matched pairs, variants nested in templates, templates in equally weighted families;
# whole-template family-stratified bootstrap (10,000 draws, seed 20261028), Bonferroni over 9 intervals.
SPECS = {"xml_minus_json": ("primary", {"xj": 1, "jj": -1, "xx": 1, "jx": -1}),
         "output_environment_interaction": ("joint", {"xx": 1, "jx": -1, "xj": -1, "jj": 1}),
         "schema_minus_jj": ("joint", {"sj": 1, "jj": -1})}
mean = lambda v: sum(v) / len(v) if v else None


def tvals(model, kind, coef):
    cells = defaultdict(dict)
    for r in O:
        if r["model"] == model and r["condition"] in coef:
            env = ("j" if r["condition"] in ("jj", "xj") else "x") if kind == "primary" else "joint"
            cells[(r["family"], r["template_id"], r["variant"], r["repetition"], env)][r["condition"]] = r["success"]
    per = defaultdict(list)
    for (f, t, v, rep, env), c in cells.items():
        per[(f, t)].append((env, v, None if any(x is None for x in c.values()) else sum(coef[k] * c[k] for k in c)))
    res = {}
    for key, ps in per.items():
        obs = []
        for e in (("j", "x") if kind == "primary" else ("joint",)):
            nested = [mean([p[2] for p in ps if p[0] == e and p[1] == v and p[2] is not None]) for v in sorted({p[1] for p in ps})]
            obs.append(mean(nested) if all(n is not None for n in nested) else None)
        res[key] = mean(obs) if all(o is not None for o in obs) else None
    return res


def favg(vals, sel):
    fm = []
    for f in FAM:
        g = [vals[(f, t)] for t in sel[f] if vals[(f, t)] is not None]
        if not g:
            return None
        fm.append(mean(g))
    return mean(fm)


tm = {f: sorted({r["template_id"] for r in O if r["family"] == f}) for f in FAM}
vals = {(m, k): tvals(m, *SPECS[k]) for m in MODELS for k in SPECS}
est = {k: favg(v, tm) for k, v in vals.items()}
rng, draws, N = random.Random(20261028), defaultdict(list), 10000
for _ in range(N):
    sel = {f: [rng.choice(tm[f]) for _ in tm[f]] for f in FAM}
    for k, v in vals.items():
        draws[k].append(favg(v, sel))
stored = {(r["model"], r["contrast"]): r for p in ("original/contrasts.csv", "muse/contrasts.csv") for r in T[p] if r["estimate"]}
CON = {}
print("## contrasts (pp): estimate | 95% interval | Bonferroni (9 intervals, nominal 99.4%)")
for k in sorted(vals):
    s = sorted(draws[k])
    CON[k] = (est[k], s[249], s[N - 251], s[27], s[N - 29])
    st = stored[k]
    assert all(abs(a - float(st[b])) < 1e-12 for a, b in zip(CON[k], ("estimate", "stability_low", "stability_high"))), k
    e, lo, hi, blo, bhi = (100 * x for x in CON[k])
    print(f"  {k[0]:5s} {k[1]:31s} {e:+.1f} | [{lo:+.1f}, {hi:+.1f}] | [{blo:+.1f}, {bhi:+.1f}]")
print("  all 9 estimates and 95% intervals equal the stored tables")

# Failure modes: format-error workflows, failed generations, error classes, phase-aware (final-only) re-parse.
print("## failure modes (main panel)")
FM = {}
for m in MODELS:
    wf = [r for r in O if r["model"] == m and r["status"] == "known"]
    g = [r for r in G if r["model"] == m]
    failed = [r for r in g if r["recorded_parse"] == "False"]
    resp = [r for r in g if r["envelope"] == "responses"]
    FM[m] = dict(workflows=len(wf), format_error_workflows=sum(r["any_format_error"] for r in wf), generations=len(g),
                 failed=len(failed), failed_by_condition=dict(sorted(Counter(r["condition"] for r in failed).items())),
                 error_classes=dict(Counter(r["error_class"] for r in failed).most_common()),
                 error_at_text_start=sum(r["error_at_text_start"] == "True" for r in failed),
                 phase_aware="not applicable (chat envelopes, no phases)" if not resp else
                 dict(failed_recovered=sum(r["final_only_parse"] == "True" for r in failed),
                      valid_broken=sum(r["recorded_parse"] == "True" and r["final_only_parse"] == "False" for r in resp),
                      valid_recorded=sum(r["recorded_parse"] == "True" for r in resp),
                      valid_final_only=sum(r["final_only_parse"] == "True" for r in resp),
                      failed_with_commentary=sum("commentary" in r["phase_pattern"] for r in failed)))
    for key, v in FM[m].items():
        print(f"  {m} {key}: {v}")
assert [(FM[m]["format_error_workflows"], FM[m]["workflows"]) for m in MODELS] == [(9, 479), (27, 478), (432, 480)]
assert [FM[m]["failed"] for m in MODELS] == [9, 30, 682]
# Workflow failures by cause: stopped after the second consecutive parse failure vs finished but scored wrong.
last = {}
for r in G:
    k = (r["model"], r["case_id"], r["condition"])
    if int(r["turn"]) >= last.get(k, (0, ""))[0]:
        last[k] = (int(r["turn"]), r["recorded_parse"])
for m in MODELS:
    known = [r for r in O if r["model"] == m and r["status"] == "known"]
    stops = sum(v[1] == "False" for k, v in last.items() if k[0] == m)
    wrong = sum(r["success"] is False for r in known) - stops
    FM[m]["failures_retry_limit_stop"], FM[m]["failures_finished_but_wrong"] = stops, wrong
    print(f"  {m} failures: {stops} stopped at the format-retry limit, {wrong} finished but scored wrong")
assert [(FM[m]["failures_retry_limit_stop"], FM[m]["failures_finished_but_wrong"]) for m in MODELS] == [(0, 12), (3, 42), (250, 0)]
assert [FM[m]["error_at_text_start"] for m in MODELS] == [4, 1, 671]
assert (FM["luna"]["phase_aware"]["failed_recovered"], FM["luna"]["phase_aware"]["valid_broken"]) == (2, 2)
assert (FM["muse"]["phase_aware"]["failed_recovered"], FM["muse"]["phase_aware"]["valid_final_only"]) == (678, 1500)
print("## all checks passed")
