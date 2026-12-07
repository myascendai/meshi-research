# Can a 150M model take load off Gemini?

The study package behind the Meshi blog post of the same name (2026-10-21). It contains anonymized per-person results, the methodology, and stdlib-only scripts that recompute **every number in the post** from `data/`.

```bash
python3 scripts/reproduce_metrics.py      # 47 assertions; exit 0 = all published numbers reproduced
```

## Question

When Meshi imports a person, a LinkedIn search returns up to five candidates. An LLM judge (Gemini 3.1 Flash Lite) accepts one, sends the person to review, or says none is the person. Can a small model take the cases it is confident about and hand the rest to Gemini, without losing matches or adding wrong ones?

## Data

There are **55,378** people whose LinkedIn identity Meshi already had on record. Each identity component sits in exactly one split:

| split | people | role |
|---|---:|---|
| train | 37,311 | ranker training |
| DEV | 5,934 | model, epoch and threshold choice |
| CAL | 5,930 | accept-calibration cross-fit; blind label audit |
| held-back test | 6,203 | **untouched** |

DEV and CAL are scored against **proxy labels**: the identity on record, which no person checked.

## Pre-registered pass bar

Fixed before training (details: [`methodology/preregistration-summary.md`](methodology/preregistration-summary.md)):

1. The small model accepts **≥ 30% of all people** without Gemini.
2. The one-sided **97.5% Clopper–Pearson upper bound** on wrong accepts per accept is **≤ 0.5%**.
3. The cascade matches at most **2 percentage points** fewer people than Gemini alone.

## Architecture: Ettin-150M first, Gemini otherwise

```
up to 5 candidates ──► Ettin-150M listwise ranker (+ learned "none")
                          │
                          ├─ calibrated P(chosen is right) ≥ 0.98765 (fixed on DEV)
                          │  AND production rule gates pass AND no rival ≥ 0.35
                          │        └──► accept ──► existing identity checks
                          │
                          └─ otherwise ──► Gemini 3.1 Flash Lite: accept / review / none
```

- **Ranker** ([`scripts/train_student.py`](scripts/train_student.py)): the person and each candidate are encoded jointly (max 256 tokens) and mean-pooled. A linear head scores each candidate, a second head scores "none", and training uses softmax cross-entropy. Settings: 2 epochs, batch 8, AdamW (2e-5 encoder, 2e-4 heads), seed-field dropout 0.15. Training took one rented A100 for about 4 h (about $8).
- **Accept calibration:** logistic regression plus Platt scaling over 16 ranker and shortlist features, cross-fit on CAL in 5 identity-component folds.
- **Threshold** ([`scripts/calibrate_threshold.py`](scripts/calibrate_threshold.py)): on DEV, take the lowest-bound threshold among those that accept ≥ 30% of people. That threshold is frozen and never searched on CAL.
- **Cascade scoring** ([`scripts/cascade_eval.py`](scripts/cascade_eval.py)): Gemini ran once over every DEV and CAL person with candidates, using the production prompt ([`methodology/gemini-judge-prompt-template.md`](methodology/gemini-judge-prompt-template.md)). The cascade reuses those saved decisions.

## Results (all reproduced by `reproduce_metrics.py`)

**Error floor.** This is each model's lowest CAL bound over every threshold tried on CAL, a choice that flatters every model:

| model | lowest CAL bound | accepted |
|---|---:|---:|
| Logistic regression | 1.12% | 31% |
| MiniLM-L6 (23M, 3 seeds) | 0.90–1.00% | 29–33% |
| Qwen3.5-0.8B + LoRA | 1.09% | 32% |
| **Ettin-150M** | **0.96%** | **63%** |

**Blind label audit.** The audit covered the 30 CAL people that Ettin or MiniLM accepted in error, mixed with 30 decoys. The evidence supported the model in **26** cases, contradicted it in **0**, and was unclear in **4** (the 4 stay counted as errors). Results at the thresholds fixed on DEV:

| model | wrong accepts | CP97.5 bound | share of all CAL people accepted |
|---|---|---|---:|
| Ettin-150M | 23 → **4** | 1.07% → **0.32%** | 54% |
| MiniLM-L6 | 26 → **3** | 1.33% → **0.31%** | 48% |

**Cascade against Gemini 3.1 Flash Lite alone.** These are paired counts of people only one system matched correctly. All three systems are scored on the original labels.

| | DEV (5,934) | CAL (5,930) |
|---|---|---|
| Ettin alone: Gemini-only / Ettin-only | 271 / 118 | 626 / 97 |
| Cascade: Gemini-only / cascade-only | **0 / 118** | **0 / 97** |
| Wrong accepts, Gemini → cascade | 34 → 33 | 46 → 45 |
| Gemini spend cut | 65% | 59% |

On DEV, Ettin took 3,514 of the 5,210 people with candidates:

| DEV | correct matches (% of all people) | Gemini $ / 1k people | wrong-accept bound |
|---|---:|---:|---:|
| Ettin first, then Gemini | 63.5% | $0.34 | 1.22% |
| Gemini 3.1 Flash Lite | 61.5% | $0.96 | 1.29% |
| Ettin alone | 58.9% | $0 | 0.81% |

**Latency.** Ettin: median 74 ms, p95 255 ms, model time on one CPU thread over 500 DEV people, excluding loading and input preparation. Gemini: median 3.8 s, p95 4.7 s, wall-clock per call.

## Scope caveats

- **Development data only.** DEV and CAL are scored against **proxy labels** that no person checked. Reviewer-corrected CAL labels are *reviewer-corrected, not certified*. The AI reviewers share one model family, and CAL had already fitted the accept calibration.
- **The held-back test is untouched.** The 0.5% error bar will be judged once, on reviewed labels, over that test. On raw DEV labels, Ettin's own bound is 0.81%, so DEV alone does not show the bar is met.
- DEV and CAL come from contacts that were later synced successfully. They are not an unbiased sample of fresh imports.
- **Production still runs Gemini alone.**

## Contents

| path | contents |
|---|---|
| `data/` | anonymized per-person decisions, threshold curves, audit verdicts, latency and run facts; [`SCHEMA.md`](data/SCHEMA.md); `synthetic_sample.jsonl` (3 fictional records showing the input schema) |
| `methodology/` | pre-registration summary, blind-audit rubric, Gemini judge prompt template (scrubbed) |
| `scripts/` | `reproduce_metrics.py`, `cascade_eval.py`, `calibrate_threshold.py` (stdlib); `train_student.py` (needs `torch`, `transformers`) |

Not included: raw search results, seed records, real identities, model weights, and per-call CPU timings, which were never saved (only their summary was).
