"""Offline recomputation for the v3.1 manuscript. No model or network calls.

Usage:
    python3 -I recompute.py <archives_dir> <tables_dir> [export_dir] > recompute_output.txt
<archives_dir> must hold original/private-audit.zip and muse/private-audit.zip (the study's private
audit archives with raw responses; not publicly released). <tables_dir> holds the stored aggregate tables.
Optional third argument: a directory to receive outcomes.csv and generations.csv (graded outcomes and
per-generation parse records; no model text), the derived data released with the paper.

Reads the two cohort audit archives in memory (zipfile); never extracts them.
The frozen strict codec is loaded from the Muse archive after a SHA-256 pin check
and executed in memory; it is the reviewed parser the study itself used.
Asserts guard every number the manuscript takes from this script.
"""
import csv, gzip, hashlib, json, random, re, sys, zipfile
from collections import Counter, defaultdict

ARCH, TABLES = sys.argv[1], sys.argv[2]
EXPORT = sys.argv[3] if len(sys.argv) > 3 else None
GENROWS = []
ORIG = zipfile.ZipFile(f"{ARCH}/original/private-audit.zip")
MUSE = zipfile.ZipFile(f"{ARCH}/muse/private-audit.zip")
CODEC_SHA = "171bfbc93a16755c81c3290be640729f3e5afd7cfe317c3153f664cd8f969448"
MARK = "Tool argument schemas (canonical JSON Schema held fixed in every condition):\n"


def load_codec():
    raw = MUSE.read("source_002/json_xml_v6/codec.py")
    assert hashlib.sha256(raw).hexdigest() == CODEC_SHA
    ns = {"__name__": "frozen_codec"}
    exec(compile(raw, "frozen_codec.py", "exec"), ns)
    return ns


CODEC = load_codec()


def parses(text, arm, schemas):
    try:
        CODEC["parse"](text, arm, schemas)
        return True
    except CODEC["FormatError"]:
        return False


def events(z, phase, row):
    out = []
    for l in gzip.decompress(z.read(f"phases/{phase}/" + row["file"])).decode().splitlines():
        try:
            out.append(json.loads(l)["payload"])
        except json.JSONDecodeError:  # one interrupted fidelity trace ends mid-line; keep durable prefix
            break
    return out


def trials(z, phase, statuses=("completed",)):
    idx = json.loads(z.read(f"phases/{phase}/index.json"))
    for tid, row in sorted(idx["trials"].items()):
        if row.get("status") in statuses and row.get("file") and not row["file"].endswith(".partial"):
            yield tid, row, events(z, phase, row)


def scan(z, phase, model=None, seg=None, acc=None):
    """Format errors, phase-aware (final-only) reparse, usage, windows, echoes."""
    acc = acc if acc is not None else defaultdict(Counter)
    for tid, row, ev in trials(z, phase):
        item = ev[0]["item"]
        if model and item["model"] != model:
            continue
        m = item["model"]
        a = acc[m]
        arm = "xml" if item["condition"][0] == "x" else "json"
        schemas = json.JSONDecoder().raw_decode(
            ev[1]["messages"][0]["content"].split(MARK, 1)[1])[0]
        fails = {e["turn"] for e in ev if e["type"] == "parsefail"}
        raws = {e["turn"]: e for e in ev if e["type"] == "raw_response"}
        res = [e for e in ev if e["type"] == "trial_result"][0]
        a["workflows"] += 1
        a["any_format_error"] += bool(fails)
        a["stop_" + res["stop_reason"]] += 1
        a[f"seg{seg}_cond_{item['condition']}"] += 1
        acc["_templates"][(m, item["template_id"], item["variant"], seg)] += 1
        gens = [e for e in ev if e["type"] == "generation" and e.get("source_kind") == "text"]
        a["any_valid_generation"] += any(g["turn"] not in fails for g in gens)
        fm = acc[("fm", m)]  # failure modes, all models, all envelope types
        fm["workflows"] += 1
        fm[f"wf_any_format_error_{item['condition']}"] += bool(fails)
        for e in ev:
            if e["type"] == "parsefail":
                fm["failed_generations"] += 1
                fm[f"failed_generations_{item['condition']}"] += 1
                fm["error_class=" + re.sub(r"(:? line \d+.*| at line \d+.*)$", "", e["error"])] += 1
                fm["error_at_text_start"] += "(char 0)" in e["error"] or e["error"].endswith("line 1, column 0")
        residual = False
        broken = False
        unrecoverable = 0
        for g in gens:
            t = g["turn"]
            assert parses(g["response"], arm, schemas) == (t not in fails), (tid, t)
            err = next((e["error"] for e in ev if e["type"] == "parsefail" and e["turn"] == t), "")
            gr = {"panel": phase.split("_")[0], "model": m, "condition": item["condition"], "case_id": item["case_id"],
                  "turn": t, "envelope": "responses", "recorded_parse": t not in fails, "phase_pattern": "",
                  "final_only_parse": "", "error_class": re.sub(r"(:? line \d+.*| at line \d+.*)$", "", err),
                  "error_at_text_start": ("(char 0)" in err or err.endswith("line 1, column 0")) if err else ""}
            GENROWS.append(gr)
            if "output" not in raws[t]["envelope"]:  # chat-completions envelope: single message, no phases
                a["generations_chat_envelope"] += 1
                gr["envelope"] = "chat"
                continue
            out = raws[t]["envelope"]["output"]
            msgs = [x for x in out if x.get("type") == "message"]
            has_comm = any(x.get("phase") == "commentary" for x in msgs)
            final = [p["text"] for x in msgs if x.get("phase") != "commentary"
                     for p in x.get("content", []) if p.get("type") == "output_text"]
            ok_final = bool(final) and parses("".join(final), arm, schemas)
            a["generations"] += 1
            a["gen_ok_recorded"] += t not in fails
            a["gen_ok_final_only"] += ok_final
            a["gen_with_commentary"] += has_comm
            a["gen_with_commentary_failed"] += has_comm and t in fails
            pattern = "+".join(str(x.get("phase")) for x in msgs)
            gr["phase_pattern"], gr["final_only_parse"] = pattern, ok_final
            if t in fails:
                a[f"gen_failed_phase_pattern={pattern}"] += 1
            elif not ok_final:
                comm_text = "".join(p["text"] for x in msgs if x.get("phase") == "commentary"
                                    for p in x.get("content", []) if p.get("type") == "output_text")
                a[f"gen_ok_but_final_only_fails_pattern={pattern}_final_empty={not ''.join(final).strip()}"
                  f"_commentary_parses={parses(comm_text, arm, schemas)}"] += 1
            if t in fails:
                a["gen_failed"] += 1
                a["gen_failed_ok_final_only"] += ok_final
                a[f"gen_failed_{item['condition']}"] += 1
                a[f"gen_failed_ok_final_only_{item['condition']}"] += ok_final
                if not ok_final:
                    residual = True
                    unrecoverable += 1
            elif not ok_final:
                a["gen_ok_but_final_only_fails"] += 1
                broken = True
        a["wf_format_error_after_final_only"] += residual if "output" in raws[min(raws)]["envelope"] else 0
        a["wf_any_format_error_final_only_incl_broken"] += (residual or broken) if "output" in raws[min(raws)]["envelope"] else 0
        if res["stop_reason"] == "format_retry_limit" and "output" in raws[min(fails)]["envelope"]:
            a["failed_wf_all_failures_recoverable"] += unrecoverable == 0
            first = min(fails)
            msgs = [x for x in raws[first]["envelope"]["output"] if x.get("type") == "message"]
            txt = "".join(p["text"] for x in msgs if x.get("phase") != "commentary"
                          for p in x["content"] if p.get("type") == "output_text")
            try:
                calls = CODEC["parse"](txt, arm, schemas)
                a["failed_wf_first_failure_parses_final_only"] += 1
                a["failed_wf_first_failure_ends_with_finish"] += calls[-1]["tool"] == "finish"
            except CODEC["FormatError"]:
                pass
        for e in ev:
            if e["type"] == "request_intent":
                acc["_window"][(phase, m, seg)] = (min(acc["_window"].get((phase, m, seg), ("~",))[0], e["utc_start"]),
                                                   max(acc["_window"].get((phase, m, seg), ("", ""))[1], e["utc_start"]))
            if e["type"] == "usage" and e.get("numeric_usage"):
                u = e["numeric_usage"]
                a["max_output_tokens_observed"] = max(a["max_output_tokens_observed"],
                                                      u.get("output_tokens", u.get("completion_tokens", 0)))
            if e["type"] == "raw_response":
                env = e.get("envelope") or {}
                a[f"returned_model={e.get('returned_model')}"] += 1
                for k in ("store", "temperature", "max_output_tokens"):
                    if k in env:
                        a[f"echo_{k}={env[k]}"] += 1
    return acc


def out(title, counter):
    print(f"## {title}")
    for k in sorted(counter, key=str):
        print(f"  {k}: {counter[k]}")


# 1. Original cohort main: three operational segments (source_006/007/008).
orig = defaultdict(Counter)
for seg, phase in enumerate(("heldout_001", "heldout_002", "heldout_003"), 1):
    scan(ORIG, phase, seg=seg, acc=orig)
out("original main / luna", orig["luna"])
out("original main / glm", orig["glm"])
print("## original main windows (first..last request intent, UTC)")
for k, v in sorted(orig["_window"].items()):
    print(f"  {k}: {v[0]} .. {v[1]}")
cells = defaultdict(set)
for (m, t, v, s) in orig["_templates"]:
    cells[(m, t, v)].add(s)
spanning = sorted(k for k, s in cells.items() if len(s) > 1)
print("## model/template/variant cells spanning >1 segment:", spanning)
for seg in (1, 2, 3):
    print(f"  seg{seg} templates:", len({t for (m, t, v, s) in orig["_templates"] if s == seg}))

# 2. Muse main and recipe.
muse = scan(MUSE, "heldout_001", seg=1)
out("muse main", muse["muse"])
print("## muse main window:", dict(muse["_window"]))
muse_r = scan(MUSE, "recipe_001", seg=1)
out("muse recipe", muse_r["muse"])

L, G, M = orig["luna"], orig["glm"], muse["muse"]
assert (L["workflows"], L["any_format_error"]) == (479, 9)
assert (G["workflows"], G["any_format_error"]) == (478, 27)
assert (M["workflows"], M["any_format_error"], M["any_valid_generation"]) == (480, 432, 474)
assert (M["gen_failed"], M["gen_failed_ok_final_only"], M["generations"], M["gen_ok_final_only"]) == (682, 678, 1504, 1500)
assert M["stop_format_retry_limit"] == 250 and M["failed_wf_first_failure_ends_with_finish"] == 0

# 2b. Failure modes, all three models: format-error workflows, failed generations, error classes,
#     and the phase-aware (final-only) re-parse where the envelope carries phases.
print("## failure modes (main panel)")
for name, acc_, m_ in (("luna", orig, "luna"), ("glm", orig, "glm"), ("muse", muse, "muse")):
    out(f"failure modes / {name}", acc_[("fm", m_)])
    a_ = acc_[m_]
    if a_["generations_chat_envelope"]:
        print(f"  phase-aware re-parse / {name}: not applicable, {a_['generations_chat_envelope']} chat-completions "
              "generations carry one message without phases; re-parse equals recorded parse")
    else:
        print(f"  phase-aware re-parse / {name}: {a_['gen_failed_ok_final_only']} of {a_['gen_failed']} failed generations "
              f"parse final-only; {a_['gen_ok_but_final_only_fails']} recorded-valid generations fail final-only; "
              f"valid {a_['gen_ok_recorded']} -> {a_['gen_ok_final_only']} of {a_['generations']}")
F = {n: acc_[("fm", n)] for n, acc_ in (("luna", orig), ("glm", orig), ("muse", muse))}
assert [F[n]["failed_generations"] for n in F] == [9, 30, 682]
assert (F["glm"]["failed_generations_xj"] + F["glm"]["failed_generations_xx"], L["gen_failed_ok_final_only"], L["gen_ok_but_final_only_fails"]) == (26, 2, 2)
assert (F["luna"]["workflows"], F["glm"]["workflows"], F["muse"]["workflows"]) == (479, 478, 480)

# 3. Other phase windows (both cohorts).
print("## phase windows (UTC)")
for z, name, phases in ((ORIG, "original", ("capability_001", "diagnostic_001", "pilot_001", "pilot_002",
                                            "recipe_002", "fidelity_001")),
                        (MUSE, "muse", ("capability_001", "pilot_001", "recipe_001", "fidelity_001"))):
    for phase in phases:
        ts = defaultdict(list)
        for tid, row, ev in trials(z, phase, ("completed", "unknown", "held")):
            for e in ev:
                if e["type"] == "request_intent":
                    ts[ev[0]["item"]["model"]].append(e["utc_start"])
        for m_, v in sorted(ts.items()):
            print(f"  {name} {phase} {m_}: {min(v)} .. {max(v)} ({len(v)} requests)")

# 4. Request parameters as frozen in each cohort's manifest.
for z, name, phase in ((ORIG, "original", "heldout_001"), (MUSE, "muse", "heldout_001")):
    man = json.loads(z.read(f"phases/{phase}/manifest.json"))
    reg = {k: {kk: vv for kk, vv in v.items() if kk != "route"} for k, v in man["registry"].items()}
    print(f"## {name} registry (routes omitted):", json.dumps(reg, sort_keys=True))
    print(f"## {name} treatments:", json.dumps({k: man["treatments"][k] for k in man["treatments"]
                                               if k not in ("recipes", "arms")}, sort_keys=True))
    print(f"## {name} bounds:", json.dumps(man["bounds"], sort_keys=True))

# 5. Segment source manifests: scientific files identical, collector changes limited.
src = ORIG.read("source_008/json_xml_v6/local.py").decode()
SCI = eval([l for l in src.splitlines() if l.startswith("SCIENCE")][0].split("=", 1)[1])
mans = {i: json.loads(ORIG.read(f"source_00{i}/source_manifest.json"))["files"] for i in (6, 7, 8)}
mm = json.loads(MUSE.read("source_002/source_manifest.json"))["files"]
print("## source manifest sha256:", {i: hashlib.sha256(ORIG.read(f"source_00{i}/source_manifest.json")).hexdigest()[:8] for i in (6, 7, 8)})
print("## scientific files:", len(SCI), "identical across segments and Muse:",
      all(mans[6][f] == mans[7][f] == mans[8][f] == mm[f] for f in SCI))
print("## files differing seg1->seg3:", sorted(f for f in mans[6] if mans[6][f] != mans[8][f]))
import ast
def defs(i):
    t = ast.parse(ORIG.read(f"source_00{i}/json_xml_v6/local.py").decode())
    return {(n.name if isinstance(n, ast.FunctionDef) else ast.unparse(n.targets[0])): ast.unparse(n)
            for n in t.body if isinstance(n, (ast.FunctionDef, ast.Assign))}
d6, d8 = defs(6), defs(8)
print("## collector definitions changed seg1->seg3:", sorted(k for k in set(d6) | set(d8) if d6.get(k) != d8.get(k)))
assert d6["build_request"] == d8["build_request"] and d6["decode_response"] == d8["decode_response"]

# 6. Contrasts: independent reimplementation; must equal stored tables. Adds Bonferroni (9 intervals).
FAM = ("configuration", "fulfillment", "relational", "transaction")
SPECS = {"xml_minus_json": ("primary", {"xj": 1, "jj": -1, "xx": 1, "jx": -1}),
         "output_environment_interaction": ("joint", {"xx": 1, "jx": -1, "xj": -1, "jj": 1}),
         "schema_minus_jj": ("joint", {"sj": 1, "jj": -1})}
mean = lambda v: sum(v) / len(v) if v else None


def tvals(rows, model, kind, coef):
    cells_ = defaultdict(dict)
    for r in rows:
        if r["model"] == model and r["condition"] in coef:
            env = ("j" if r["condition"] in ("jj", "xj") else "x") if kind == "primary" else "joint"
            cells_[(r["family"], r["template_id"], r["variant"], r["repetition"], env)][r["condition"]] = r["success"]
    per = defaultdict(list)
    for (f, t, v, rep, env), c in cells_.items():
        per[(f, t)].append((env, v, None if any(x is None for x in c.values()) else sum(coef[k] * c[k] for k in c)))
    res = {}
    for key, ps in per.items():
        envs = ("j", "x") if kind == "primary" else ("joint",)
        variants = sorted({p[1] for p in ps})
        obs = []
        for e in envs:
            nested = [mean([p[2] for p in ps if p[0] == e and p[1] == v and p[2] is not None]) for v in variants]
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


def contrasts(rows, models, seed=20261028, n=10000):
    tm = {f: sorted({r["template_id"] for r in rows if r["family"] == f}) for f in FAM}
    vals = {(m, k): tvals(rows, m, *SPECS[k]) for m in models for k in SPECS}
    est = {k: favg(v, tm) for k, v in vals.items()}
    rng, draws = random.Random(seed), defaultdict(list)
    for _ in range(n):
        sel = {f: [rng.choice(tm[f]) for _ in tm[f]] for f in FAM}
        for k, v in vals.items():
            draws[k].append(favg(v, sel))
    res = {}
    for k, d in draws.items():
        if est[k] is not None and all(x is not None for x in d):
            s = sorted(d)
            res[k] = (est[k], (s[249], s[n - 251]), (s[27], s[n - 29]))
    return res


ro = json.loads(ORIG.read("receipts/heldout_003_verified.json"))["outcomes"]
rm = json.loads(MUSE.read("receipts/heldout_001_verified.json"))["outcomes"]
res = {**contrasts(ro, ["luna", "glm", "kimi"]), **contrasts(rm, ["muse"])}
stored = {}
for p in ("original/contrasts.csv", "muse/contrasts.csv"):
    for r in csv.DictReader(open(f"{TABLES}/{p}")):
        if r["estimate"]:
            stored[(r["model"], r["contrast"])] = tuple(float(r[c]) for c in ("estimate", "stability_low", "stability_high"))
print("## contrasts (pp): estimate | 95% percentile | Bonferroni-adjusted 99.44% percentile")
for k, (e, ci, bf) in sorted(res.items()):
    assert all(abs(a - b) < 1e-12 for a, b in zip((e, *ci), stored[k])), k
    print(f"  {k[0]:5s} {k[1]:31s} {100*e:+.1f} | [{100*ci[0]:+.1f}, {100*ci[1]:+.1f}] | [{100*bf[0]:+.1f}, {100*bf[1]:+.1f}]")
assert len(res) == 9
print("  reproduced all 9 stored estimates and 95% intervals exactly")

# 7. Usage per request (known-usage requests only; reasoning is a subset of output).
print("## usage per known-usage request, main panel")
for p in ("original/usage.csv", "muse/usage.csv"):
    for r in csv.DictReader(open(f"{TABLES}/{p}")):
        if r["phase"] == "heldout":
            known = int(r["requests"]) - int(r["output_tokens_unknown_requests"])
            o, re_ = int(r["output_tokens"]), int(r["reasoning_tokens"])
            print(f"  {r['model']}: requests {r['requests']} known {known} output/request {o/known:.1f} "
                  f"reasoning share {100*re_/o:.1f}% visible(non-reasoning)/request {(o-re_)/known:.1f}")
by = defaultdict(lambda: [0, 0, 0])
for tid, row, ev in trials(MUSE, "heldout_001"):
    comm = {e["turn"]: any(x.get("phase") == "commentary" for x in e["envelope"].get("output", []))
            for e in ev if e["type"] == "raw_response"}
    for e in ev:
        if e["type"] == "usage":
            u = e["numeric_usage"]
            b = by["with commentary" if comm.get(e["turn"]) else "without commentary"]
            b[0] += 1; b[1] += u["output_tokens"]; b[2] += u["output_tokens_details"]["reasoning_tokens"]
for k, (n_, o, r_) in sorted(by.items()):
    print(f"  muse responses {k}: {n_}, output/request {o/n_:.1f}, reasoning share {100*r_/o:.1f}%")

# 8. Worked example: stored successful trace, re-rendered in both encodings by the frozen codec.
CASE = "heldout-fulfillment-all-lines-ordinary"
print("## worked example gold:", json.dumps(json.loads(ORIG.read("source_008/json_xml_v6/gold.json"))[CASE]))
for tid, row, ev in trials(ORIG, "heldout_001"):
    it = ev[0]["item"]
    if it["case_id"] == CASE and it["model"] == "luna" and it["condition"] == "xj":
        prompt = ev[1]["messages"][0]["content"]
        schemas = json.JSONDecoder().raw_decode(prompt.split(MARK, 1)[1])[0]
        print("  public case:", prompt[prompt.index("Public case:") + 13:].split("\n")[0])
        for g in (e for e in ev if e["type"] == "generation"):
            calls = CODEC["parse"](g["response"], "xml", schemas)
            print("  JSON:", CODEC["render"](calls, "json", schemas))
            print("  XML :", CODEC["render"](calls, "xml", schemas))
        break
if EXPORT:  # derived release data: graded outcomes and parse records only, no response text
    keep = ("panel", "model", "condition", "family", "template_id", "variant", "repetition", "case_id", "status",
            "success", "semantic", "preservation", "finished", "any_format_error")
    with open(f"{EXPORT}/outcomes.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keep, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(sorted(ro + rm, key=lambda r: (r["model"], r["case_id"], r["condition"])))
    with open(f"{EXPORT}/generations.csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(GENROWS[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(sorted((r for r in GENROWS if r["panel"] == "heldout"), key=lambda r: (r["model"], r["case_id"], r["condition"], r["turn"])))
print("## done")
