#!/usr/bin/env python3
"""Risk-coverage curve and threshold selection for a student's accept probability.

Stdlib only. Two entry points:

  # Curve from per-person rows. Rows carry only the frozen-policy accept flag, so this
  # covers thresholds at or above the frozen DEV threshold (ponytail: the full curve
  # down to 0.85 needs the gate outcome per person; use the breakpoint table instead):
  python3 scripts/calibrate_threshold.py rows data/persons_dev.csv --model ettin

  # Lowest-bound operating point from the published breakpoint table:
  python3 scripts/calibrate_threshold.py curve data/threshold_curves.csv --model ettin --split cal

Selection rule used in the study (pre-registered): on DEV, among thresholds whose
all-person accept share is >= 30%, take the one with the lowest one-sided 97.5%
Clopper-Pearson upper bound on wrong accepts per accept. That threshold is then
frozen and applied to CAL. Searching thresholds on CAL itself ("lowest bound over
all thresholds tried") flatters every model and is reported only as a diagnostic.

Accept probability upstream of this script: a 5-fold, identity-component-grouped
cross-fit of logistic regression + Platt scaling over 16 ranker/shortlist features,
fit on CAL, applied out-of-fold to CAL and as a 5-model ensemble mean to DEV
(see methodology/preregistration-summary.md). Only accepts that also pass the
unchanged production rule gates and have probability >= 0.85 enter the curve.
"""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cascade_eval import cp_upper  # noqa: E402

MIN_ACCEPT_SHARE = 0.30
MAX_BOUND = 0.005


def curve_from_rows(rows, model):
    """Breakpoints over gated accepts, highest probability first (ties share a breakpoint)."""
    pts = sorted(((float(r[f'{model}_accept_probability']), r[f'{model}_choice_label_positive'] == '1')
                  for r in rows if r[f'{model}_accepted'] == '1'), key=lambda x: -x[0])
    out, wrong = [], 0
    for i, (p, ok) in enumerate(pts):
        wrong += not ok
        if i + 1 == len(pts) or pts[i + 1][0] != p:
            out.append({'threshold': p, 'accepts': i + 1, 'wrong_accepts': wrong})
    return out


def with_bounds(points, persons):
    return [{**p, 'accept_share': p['accepts'] / persons,
             'wrong_cp975_upper': cp_upper(p['wrong_accepts'], p['accepts'])} for p in points]


def lowest_bound(points):
    return min(points, key=lambda p: (p['wrong_cp975_upper'], -p['accepts']))


def select_threshold(points):
    """Pre-registered DEV rule: lowest bound subject to accept share >= 30%."""
    eligible = [p for p in points if p['accept_share'] >= MIN_ACCEPT_SHARE]
    return lowest_bound(eligible) if eligible else None


def read_curve(path, model, split):
    with open(path, newline='') as f:
        return [{'threshold': float(r['threshold']), 'accepts': int(r['accepts']), 'wrong_accepts': int(r['wrong_accepts'])}
                for r in csv.DictReader(f) if r['model'] == model and r['split'] == split]


if __name__ == '__main__':
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=('rows', 'curve'))
    ap.add_argument('path')
    ap.add_argument('--model', default='ettin')
    ap.add_argument('--split', default='dev')
    ap.add_argument('--persons', type=int, help='all-person denominator (default: rows in file / 5934 DEV / 5930 CAL)')
    a = ap.parse_args()
    if a.mode == 'rows':
        with open(a.path, newline='') as f:
            rows = list(csv.DictReader(f))
        pts = with_bounds(curve_from_rows(rows, a.model), a.persons or len(rows))
    else:
        pts = with_bounds(read_curve(a.path, a.model, a.split), a.persons or {'dev': 5934, 'cal': 5930}[a.split])
    print(json.dumps({'breakpoints': len(pts), 'lowest_bound_any_share': lowest_bound(pts),
                      'selected_at_30pct_share': select_threshold(pts),
                      'passes_bar': bool((s := select_threshold(pts)) and s['wrong_cp975_upper'] <= MAX_BOUND)}, indent=2))
