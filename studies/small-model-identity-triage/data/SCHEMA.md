# Data schema

Every identifier is a sequential pseudonym (`dev_person_00001`, `cal_audit_001`, ...).
The map from pseudonym to real person was random at export time and was never written
down. These files hold no names, profile URLs, company names, emails, event names,
free text, or internal IDs. The raw inputs (search results, seed records) and the
model weights are not published.

`1`/`0` are booleans. An empty cell means "not applicable" (for example, no student
score for a person whose search failed).

## `split_counts.csv`

People per split. In total, 55,378 people whose LinkedIn identity Meshi already had on record.

| split | meaning |
|---|---|
| train | used to train the rankers |
| dev | development set: model choice and threshold selection |
| cal | development set: fitted the accept calibration (5-fold cross-fit) and was used for the label audit |
| test, test_real | the held-back test (`test_real` is a small subset with real-import provenance); not opened |
| gold, refused | empty |

## `persons_dev.csv`, `persons_cal.csv`

One row per person. 5,934 DEV and 5,930 CAL.

| column | type | meaning |
|---|---|---|
| person | id | pseudonym |
| split | `dev`/`cal` | |
| retrieval_status | `sendable`/`empty`/`failed` | search returned candidates / returned none / failed |
| n_candidates | 0–5 | shortlist length after production truncation |
| n_label_positive_candidates | int | number of shortlist candidates matching the on-record identity (proxy label). 0 means none of the candidates is the person, according to the label |
| ettin_accept_probability | float | calibrated probability that Ettin's chosen candidate is right (CAL: out-of-fold; DEV: mean of the 5 CAL-fitted heads) |
| ettin_chose_candidate | bool | Ettin ranked a candidate above its learned "none" option |
| ettin_choice_label_positive | bool | that candidate is label-positive (empty if no candidate chosen) |
| ettin_accepted | bool | accepted by the frozen policy: probability ≥ 0.98765 (fixed on DEV), passes the unchanged production rule gates and the competitor veto |
| minilm_* | | the same four columns for MiniLM-L6, seed 2027, threshold 0.98378 |
| gemini_action | `accept`/`review`/`none` | Gemini 3.1 Flash Lite with the production prompt, parser and gates. Empty and failed retrievals are `none` without a call |
| gemini_accept_label_positive | bool | Gemini's accepted candidate is label-positive (empty unless `accept`) |
| gemini_call_failed | bool | transport failure, scored as `review` |
| gemini_cost_nanousd | int | the call's billed cost in 1e-9 USD (0 when no call was made) |
| gemini_latency_ms | float | wall-clock per call (empty when no call was made) |

The cascade is computed, not stored: if `ettin_accepted` then Ettin's choice, else `gemini_action`.

## `threshold_curves.csv`

The risk-coverage breakpoints of each student's accept probability (gated accepts with probability ≥ 0.85, sorted by probability).

| column | meaning |
|---|---|
| model | `logistic`, `minilm_seed{1729,2027,31337}`, `qwen_lora`, `ettin` |
| split | `cal` (all models) or `dev` (Ettin, MiniLM seed 2027) |
| threshold | accept if probability ≥ threshold |
| accepts, wrong_accepts | cumulative counts at that threshold (proxy labels) |

## `label_audit_cal.csv`, `label_audit_dev.csv`

One row per audited person: CAL 30 apparent errors + 30 decoys; DEV 23 + 23.

| column | values |
|---|---|
| case | pseudonym for the audit case |
| person | links to `persons_*.csv` |
| case_type | `apparent_error` (a model accept the proxy label calls wrong) or `decoy` (an accept both models made that the label calls right) |
| verdict | `supports_model` / `contradicts_model` / `unclear`, from the final best-judgment verdict on the model's chosen candidate |
| strict_rubric_verdict | `unclear` when every strict axis (same human, acceptable account, exact URL) came back unknown |
| reviewers_agreed | the two blind reviewers gave the same best judgment |
| resolver_used | a third reviewer resolved a disagreement |

## `student_cpu_latency_summary.csv`

Aggregate CPU timings over the same 500 DEV people (reservoir sample, seed 1729, drawn without labels). FP32 eager PyTorch on a shared workstation. Covers serialization, tokenization and the forward pass. Excludes model loading and input preparation. Per-call timings were not kept, so only these summaries exist.

## `run_facts.json`

The Ettin training run (GPU, hourly price, duration), the Gemini rate pin used for cost, and the two frozen DEV thresholds.

## `synthetic_sample.jsonl`

Three **fictional** people that show the model's input schema. Names, companies and domains are invented, and the `.example` domains are reserved. `seed` holds the import record, `candidates` holds up to five search results, and `gold_index` is the label (`null` means none of the candidates is the person). Only the email domain reaches the student, never the full address.
