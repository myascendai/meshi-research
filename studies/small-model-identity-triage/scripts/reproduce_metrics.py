#!/usr/bin/env python3
"""Recompute and assert every number published in "Can a 150M model take load off Gemini?".

Stdlib only; reads data/ only. Exit code 0 means every assertion held.

    python3 scripts/reproduce_metrics.py
"""
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from cascade_eval import cp_upper, evaluate, load  # noqa: E402
from calibrate_threshold import lowest_bound, read_curve, select_threshold, with_bounds  # noqa: E402

DATA = HERE.parent / 'data'
checks = []


def check(name, got, want):
    assert got == want, f'{name}: got {got!r}, published {want!r}'
    checks.append(name)
    print(f'ok  {name}: {got}')


def pct(x, digits=0):
    return round(100 * x, digits)


def rows(name):
    with open(DATA / name, newline='') as f:
        return list(csv.DictReader(f))


dev, cal = load(DATA / 'persons_dev.csv'), load(DATA / 'persons_cal.csv')
N_DEV, N_CAL = len(dev), len(cal)

# 1. Data split -------------------------------------------------------------------
split = {r['split']: int(r['persons']) for r in rows('split_counts.csv')}
check('people with LinkedIn identity on record', sum(split.values()), 55378)
check('DEV people', N_DEV, split['dev'])
check('CAL people', N_CAL, split['cal'])
check('split sizes train/dev/cal/held-back test (test + test_real)',
      (split['train'], split['dev'], split['cal'], split['test'] + split['test_real']), (37311, 5934, 5930, 6203))

# 2. Error floor on CAL: lowest bound over all thresholds tried on CAL ------------
def floor(model):
    p = lowest_bound(with_bounds(read_curve(DATA / 'threshold_curves.csv', model, 'cal'), N_CAL))
    return pct(p['wrong_cp975_upper'], 2), pct(p['accept_share'])

check('logistic regression CAL floor (bound %, accepted %)', floor('logistic'), (1.12, 31))
minilm = [floor(f'minilm_seed{s}') for s in (1729, 2027, 31337)]
check('MiniLM-L6 CAL floor bound range %', (min(b for b, _ in minilm), max(b for b, _ in minilm)), (0.90, 1.00))
check('MiniLM-L6 CAL floor accepted range %', (min(a for _, a in minilm), max(a for _, a in minilm)), (29, 33))
check('Qwen3.5-0.8B LoRA CAL floor', floor('qwen_lora'), (1.09, 32))
check('Ettin-150M CAL floor', floor('ettin'), (0.96, 63))
check('every model floor above the 0.5% bar',
      all(b > 0.5 for b, _ in [floor('logistic'), floor('qwen_lora'), floor('ettin'), *minilm]), True)

# 3. DEV-fixed thresholds (pre-registered rule reproduces the frozen thresholds) --
facts = json.load(open(DATA / 'run_facts.json'))
for model, key, n_acc, n_wrong in (('ettin', 'ettin', 3514, 18), ('minilm_seed2027', 'minilm_seed2027', 3283, 20)):
    s = select_threshold(with_bounds(read_curve(DATA / 'threshold_curves.csv', model, 'dev'), N_DEV))
    check(f'{model} DEV threshold selected by the >=30% / lowest-bound rule',
          (round(s['threshold'], 9), s['accepts'], s['wrong_accepts']),
          (round(facts['frozen_dev_thresholds'][key], 9), n_acc, n_wrong))
check('Ettin DEV accepts in persons table match the frozen rule', sum(r['ettin_accepted'] == '1' for r in dev), 3514)

# 4. Blind label audit on CAL ----------------------------------------------------
audit = rows('label_audit_cal.csv')
errors = [a for a in audit if a['case_type'] == 'apparent_error']
decoys = [a for a in audit if a['case_type'] == 'decoy']
check('CAL apparent errors audited / decoys', (len(errors), len(decoys)), (30, 30))
tally = lambda cases, v: sum(c['verdict'] == v for c in cases)  # noqa: E731
check('apparent errors: supported / contradicted / unclear',
      tuple(tally(errors, v) for v in ('supports_model', 'contradicts_model', 'unclear')), (26, 0, 4))
check('decoys contradicted', tally(decoys, 'contradicts_model'), 0)
check('a resolver was used exactly when the two reviewers disagreed',
      all((c['resolver_used'] == '1') == (c['reviewers_agreed'] == '0') for c in audit), True)

by_person = {r['person']: r for r in cal}
verdict = {a['person']: a['verdict'] for a in audit}
for model, n_acc, wrong0, wrong1, b0, b1, share in (('ettin', 3221, 23, 4, 1.07, 0.32, 54),
                                                    ('minilm', 2862, 26, 3, 1.33, 0.31, 48)):
    accepted = [r for r in cal if r[f'{model}_accepted'] == '1']
    wrong = [r for r in accepted if r[f'{model}_choice_label_positive'] != '1']
    assert all(r['person'] in verdict for r in wrong), 'every apparent error was audited'
    # Correction rule: only "supports_model" flips a wrong to right; "unclear" stays wrong.
    corrected = len(wrong) - sum(verdict[r['person']] == 'supports_model' for r in wrong) \
        + sum(verdict.get(r['person']) == 'contradicts_model' for r in accepted if r not in wrong)
    check(f'{model} CAL accepts at DEV-fixed threshold', len(accepted), n_acc)
    check(f'{model} CAL wrong accepts original -> corrected', (len(wrong), corrected), (wrong0, wrong1))
    check(f'{model} CAL bound % original -> corrected',
          (pct(cp_upper(len(wrong), len(accepted)), 2), pct(cp_upper(corrected, len(accepted)), 2)), (b0, b1))
    check(f'{model} share of all CAL people accepted %', pct(len(accepted) / N_CAL), share)
    check(f'{model} clears the pre-registered bar on corrected labels',
          cp_upper(corrected, len(accepted)) <= 0.005 and len(accepted) / N_CAL >= 0.30, True)
check('union of Ettin and MiniLM apparent errors = audited errors',
      len({r['person'] for r in cal for m in ('ettin', 'minilm')
           if r[f'{m}_accepted'] == '1' and r[f'{m}_choice_label_positive'] != '1'}), 30)
dev_audit = rows('label_audit_dev.csv')
check('strict rubric (proof of account / exact URL): every case unknown, DEV and CAL',
      {c['strict_rubric_verdict'] for c in dev_audit + audit}, {'unclear'})

# 5. Paired wins, wrong accepts, coverage, spend vs Gemini 3.1 Flash Lite ---------
D, C = evaluate(dev), evaluate(cal)
for name, r, alone, pair, wrong in (('DEV', D, (271, 118), (0, 118), (34, 33)),
                                    ('CAL', C, (626, 97), (0, 97), (46, 45))):
    pv = r['paired_vs_gemini']
    check(f'{name} Ettin alone vs Gemini: Gemini-only / Ettin-only',
          (pv['ettin_alone']['gemini_only'], pv['ettin_alone']['ettin_only']), alone)
    check(f'{name} pair vs Gemini: Gemini-only / pair-only',
          (pv['cascade']['gemini_only'], pv['cascade']['cascade_only']), pair)
    check(f'{name} wrong accepts Gemini -> pair', (r['gemini']['wrong'], r['cascade']['wrong']), wrong)
check('DEV people / with candidates / taken by Ettin', (D['persons'], D['sendable'], D['ettin_accepts_sendable']),
      (5934, 5210, 3514))
check('DEV correct matches % of all people: pair / Gemini / Ettin alone',
      (pct(D['cascade']['correct_coverage'], 1), pct(D['gemini']['correct_coverage'], 1),
       pct(D['ettin']['correct_coverage'], 1)), (63.5, 61.5, 58.9))
check('DEV Gemini $ per 1,000 people: pair / Gemini',
      (round(D['cascade']['gemini_usd_per_1000_persons'], 2), round(D['gemini']['gemini_usd_per_1000_persons'], 2)),
      (0.34, 0.96))
check('Ettin alone spends no Gemini', D['ettin']['gemini_usd_per_1000_persons'], 0.0)
check('Gemini spend cut % (CAL, DEV)', (pct(C['gemini_spend_cut']), pct(D['gemini_spend_cut'])), (59, 65))
check('DEV wrong-accept bound %: Ettin / pair / Gemini',
      (pct(D['ettin']['wrong_cp975_upper'], 2), pct(D['cascade']['wrong_cp975_upper'], 2),
       pct(D['gemini']['wrong_cp975_upper'], 2)), (0.81, 1.22, 1.29))
check('pre-registered recall bar: pair loses <= 2 pp vs Gemini (DEV, CAL)',
      all(r['cascade']['correct_coverage'] - r['gemini']['correct_coverage'] >= -0.02 for r in (D, C)), True)
check('Ettin accepts >= 30% of all people (DEV, CAL)',
      all(r['ettin']['accept_coverage'] >= 0.30 for r in (D, C)), True)

# 6. Latency and training cost --------------------------------------------------
lat = {(r['model'], r['cpu_threads']): r for r in rows('student_cpu_latency_summary.csv')}
e = lat[('ettin', '1')]
check('Ettin CPU latency (people, median ms, p95 ms), 1 thread',
      (int(e['persons']), round(float(e['p50_ms'])), round(float(e['p95_ms']))), (500, 74, 255))
check('Gemini wall-clock per call (median s, p95 s), DEV',
      (round(D['gemini_latency_ms']['p50'] / 1000, 1), round(D['gemini_latency_ms']['p95'] / 1000, 1)), (3.8, 4.7))
t = facts['ettin_training_run']
check('Ettin training: about four hours on one A100',
      (round(t['training_start_to_teardown_hours']), t['gpu'].startswith('1x A100')), (4, True))
check('Ettin training cost about $8', round(t['launch_to_teardown_hours'] * t['price_usd_per_hour']), 8)

print(f'\nALL {len(checks)} CHECKS PASSED')
