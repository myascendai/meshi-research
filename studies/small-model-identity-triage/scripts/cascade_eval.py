#!/usr/bin/env python3
"""Score Ettin alone, Gemini alone, and the cascade (Ettin first, Gemini otherwise).

Stdlib only. Reads an anonymized persons table (data/persons_dev.csv or persons_cal.csv).

    python3 scripts/cascade_eval.py data/persons_dev.csv
    python3 scripts/cascade_eval.py data/persons_dev.csv --threshold 0.99

Correctness uses proxy labels: an accept is correct when the accepted candidate is
in the person's on-record (label-positive) set. Review/none are never "correct
matches". Coverage denominators are ALL persons in the split, including empty
shortlists and failed retrievals.
"""
import argparse
import csv
import math

FROZEN_ETTIN_THRESHOLD = 0.9876459826549369  # fixed on DEV, never searched on CAL


def cp_upper(wrong, n, alpha=0.025):
    """One-sided (1 - alpha) Clopper-Pearson upper bound on wrong/n. Exact, by bisection."""
    if n == 0:
        return None
    if wrong >= n:
        return 1.0
    if wrong == 0:
        return 1 - alpha ** (1 / n)

    def cdf(p):
        return math.fsum(math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                                  + k * math.log(p) + (n - k) * math.log1p(-p)) for k in range(wrong + 1))
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if cdf(mid) > alpha else (lo, mid)
    return (lo + hi) / 2


def mcnemar_two_sided(b, c):
    n = b + c
    if not n:
        return 1.0
    return min(1.0, 2 * math.fsum(math.comb(n, k) for k in range(min(b, c) + 1)) / 2 ** n)


def quantile(values, p):
    """Linear interpolation (numpy default)."""
    v = sorted(values)
    x = (len(v) - 1) * p
    lo, hi = math.floor(x), math.ceil(x)
    return v[lo] + (v[hi] - v[lo]) * (x - lo)


def load(path):
    with open(path, newline='') as f:
        return list(csv.DictReader(f))


def flag(value):
    return value == '1'


def ettin_accepts(row, threshold=FROZEN_ETTIN_THRESHOLD):
    # ponytail: rows only carry the frozen-policy accept (threshold + deterministic gates).
    # A higher threshold is exact (subset of gated accepts); a lower one would need the gates rerun.
    if threshold < FROZEN_ETTIN_THRESHOLD:
        raise ValueError('Thresholds below the frozen DEV threshold need the production gates; not in this table')
    return flag(row['ettin_accepted']) and float(row['ettin_accept_probability']) >= threshold


def evaluate(rows, threshold=FROZEN_ETTIN_THRESHOLD):
    n = len(rows)
    sys_ = {'ettin': {'acc': 0, 'ok': [], 'cost': 0},
            'gemini': {'acc': 0, 'ok': [], 'cost': 0},
            'cascade': {'acc': 0, 'ok': [], 'cost': 0}}
    for r in rows:
        s_acc = ettin_accepts(r, threshold)
        s_ok = s_acc and flag(r['ettin_choice_label_positive'])
        g_acc = r['gemini_action'] == 'accept'
        g_ok = g_acc and flag(r['gemini_accept_label_positive'])
        cost = int(r['gemini_cost_nanousd'])
        for name, acc, ok, spend in (('ettin', s_acc, s_ok, 0),
                                     ('gemini', g_acc, g_ok, cost),
                                     ('cascade', s_acc or g_acc, s_ok if s_acc else g_ok, 0 if s_acc else cost)):
            sys_[name]['acc'] += acc
            sys_[name]['ok'].append(ok)
            sys_[name]['cost'] += spend
    out = {'persons': n, 'sendable': sum(r['retrieval_status'] == 'sendable' for r in rows),
           'ettin_accepts_sendable': sum(ettin_accepts(r, threshold) for r in rows if r['retrieval_status'] == 'sendable')}
    for name, s in sys_.items():
        correct = sum(s['ok'])
        wrong = s['acc'] - correct
        # Every person is its own identity component here, so every person is a CP unit.
        out[name] = {'accepts': s['acc'], 'correct': correct, 'wrong': wrong,
                     'correct_coverage': correct / n, 'accept_coverage': s['acc'] / n,
                     'wrong_cp975_upper': cp_upper(wrong, s['acc']),
                     'gemini_usd_per_1000_persons': s['cost'] / 1e9 * 1000 / n}
    g, s, c = sys_['gemini']['ok'], sys_['ettin']['ok'], sys_['cascade']['ok']
    alone = (sum(x and not y for x, y in zip(g, s)), sum(y and not x for x, y in zip(g, s)))
    pair = (sum(x and not y for x, y in zip(g, c)), sum(y and not x for x, y in zip(g, c)))
    out['paired_vs_gemini'] = {
        'ettin_alone': {'gemini_only': alone[0], 'ettin_only': alone[1], 'mcnemar_p': mcnemar_two_sided(*alone)},
        'cascade': {'gemini_only': pair[0], 'cascade_only': pair[1], 'mcnemar_p': mcnemar_two_sided(*pair)}}
    out['gemini_spend_cut'] = 1 - sys_['cascade']['cost'] / sys_['gemini']['cost']
    lat = [float(r['gemini_latency_ms']) for r in rows if r['gemini_latency_ms']]
    out['gemini_latency_ms'] = {'calls': len(lat), 'p50': quantile(lat, .5), 'p95': quantile(lat, .95)}
    return out


if __name__ == '__main__':
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument('persons_csv')
    ap.add_argument('--threshold', type=float, default=FROZEN_ETTIN_THRESHOLD)
    a = ap.parse_args()
    print(json.dumps(evaluate(load(a.persons_csv), a.threshold), indent=2))
