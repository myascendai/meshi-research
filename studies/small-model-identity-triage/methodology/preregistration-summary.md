# Pre-registration summary

This summarizes the bars, rules and protocols the study fixed before the data they govern was read. Internal tracker IDs, file paths and spend ledgers have been removed.

## Task

A person imported into Meshi has a seed record: name, and sometimes a company, role, email and location. A LinkedIn search returns a shortlist of up to five candidates, in production order. The judge accepts one candidate, sends the person to review, or says none of the candidates is the person. A wrong accept attaches a stranger's profile to someone. A review only costs time.

## Data

There are 55,378 people whose LinkedIn identity Meshi already had on record (synced). Each one is assigned to exactly one split, and people who share an identity component are kept in the same split:

| split | people | use |
|---|---:|---|
| train | 37,311 | ranker training |
| DEV | 5,934 | model choice, epoch choice, threshold choice |
| CAL | 5,930 | 5-fold grouped cross-fit of the accept calibration; label audit |
| held-back test | 6,203 (5,970 + 233) | **not opened** |

The labels are **proxy labels**: a candidate is "label-positive" if its profile is the identity Meshi had on record. No person checked them. DEV and CAL are drawn from contacts that were later synced successfully, so they are not an unbiased sample of fresh imports.

## Pass bar (fixed before training)

1. **Coverage:** the student accepts at least **30% of all people**. The denominator includes people with empty shortlists and failed searches.
2. **Safety:** the one-sided **97.5% Clopper–Pearson upper bound** on wrong accepts per accept is **at most 0.5%**.
3. **Recall:** the cascade (student first, Gemini otherwise) matches at most **2 percentage points** fewer people correctly than Gemini alone. In the staging protocol this is a paired non-inferiority test with a 2 pp margin at one-sided α = 0.025, using exact CP marginal bounds.

The CP unit is one representative person per identity component, chosen without looking at labels. In DEV and CAL every component contains exactly one person.

## Students

| model | parameters | notes |
|---|---:|---|
| Logistic regression | — | 16 hand-built ranker/shortlist features; baseline |
| MiniLM-L6 cross-encoder | 23M | three seeds (1729, 2027, 31337) |
| Qwen3.5-0.8B + LoRA | 0.8B | decoder; stopped: it changed its top-1 choice for 17.5% of DEV people when candidate order was reversed |
| Ettin-150M (ModernBERT family) | 150M | one seed (1729); hyperparameters inherited unchanged from MiniLM |

The encoder rankers are listwise: each candidate gets a score, a learned "none" option gets a score, and the loss is softmax cross-entropy (`scripts/train_student.py`). Ettin settings: AdamW, encoder learning rate 2e-5, head learning rate 2e-4, weight decay 0.01, batch 8, 2 epochs, max 256 tokens, seed-field dropout 0.15. Training ran on one rented A100.

## Accept calibration and threshold

- The accept probability comes from logistic regression plus Platt scaling over 16 features: ranker probability, margin over the runner-up and over "none", shortlist size, the production rule gates, name-score ties, email-brand and role overlap. It is cross-fit on CAL in 5 identity-component folds (nested grouped Platt). CAL gets out-of-fold predictions. DEV gets the mean of the 5 fold models.
- An accept also requires the **unchanged production rule gates** and a **competitor veto**: no other open candidate may have probability ≥ 0.35.
- **Threshold rule:** on DEV, among thresholds with an all-person accept share ≥ 30%, take the one with the lowest CP97.5 bound. That threshold is frozen and applied to CAL, never searched on CAL. Ettin's frozen threshold is 0.98765 (DEV: 3,514 accepts, 18 wrong). MiniLM seed 2027's is 0.98378 (DEV: 3,283 accepts, 20 wrong).
- The "error floor" chart reports each model's lowest bound over every threshold tried **on CAL**. That choice flatters every model, so it is a diagnostic and not a pass test.

## Label audit (CAL), pre-registered before any CAL row was read

- **Audit set:** every CAL person whose accepted candidate is label-wrong for Ettin or for MiniLM (seed 2027) at the DEV-fixed thresholds. Union: 30 people, with no cap and no exclusions.
- **Decoys:** 30 people drawn uniformly, without replacement (seed 20261018), from CAL people that both models accept with label-correct choices.
- **Protocol:** see `label-audit-rubric.md`.
- **Correction rule:** a label-wrong accept becomes correct **only** if the final best-judgment verdict says the source matches the model's chosen candidate. `cannot_tell` (reported as "unclear") and unresolved cases **stay wrong**. A decoy the reviewers contradict becomes a new wrong. The strict rubric is reported but never used to correct a label.
- **Bar after correction:** CP97.5 ≤ 0.5% and all-person accept share ≥ 30%, at the DEV-fixed threshold.

An earlier audit of DEV used the same design (23 apparent errors + 23 decoys). Under the strict rubric, which requires proof of the account or its exact URL, every case came back unknown, because the saved search results hold no such evidence. Best judgment on DEV: 14 of 23 favoured the model, 1 favoured the label, 8 were unclear.

## Comparison with Gemini

- **Comparator:** Gemini 3.1 Flash Lite, the model deployed at the judge step, with the production prompt, settings, parser and gates (`gemini-judge-prompt-template.md`). It ran once over every DEV and CAL person with candidates. There was no second call: the cascade reuses the same saved Gemini decision.
- **Systems:** Ettin alone (an accept or nothing); Gemini alone; the cascade (Ettin's accept if it accepts, otherwise Gemini's decision).
- **Scoring:** proxy labels. A correct match means the accepted candidate is label-positive. Coverage is correct matches divided by **all** people.
- **Paired counts:** people only one system matched correctly. The two-sided exact McNemar test is reported.
- **Cost:** billed Gemini cost per call, from the provider's published rate at the time ($0.25 per 1M input tokens, $1.50 per 1M output tokens, thinking included).

## What is and is not claimed

- Everything here is on **development data** (DEV/CAL) scored against **proxy labels**. The **held-back test has not been opened**.
- Reviewer-corrected CAL labels are "reviewer-corrected, not certified". The reviewers are one model family, so their errors may be correlated. They judged from limited saved facts, and a model-supporting verdict cannot rule out a second account. CAL also fitted the accept calibration before it was relabeled.
- **Production still runs Gemini alone.**
- The final decision is a single sealed evaluation on the held-back test, with frozen model, threshold, gates, prompts, comparators and analysis. The error bar is judged once there, on reviewed labels.
