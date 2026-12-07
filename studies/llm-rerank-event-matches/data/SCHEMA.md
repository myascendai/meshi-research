# Data schema

All IDs are anonymous. `goal_01`..`goal_10` are the 10 goals in experiment order. `cand_001`..`cand_298`
are the 298 distinct attendees who appear in any released pool, numbered in a random order. The real
event has 366 attendees; people who never entered a pool do not appear. The same `cand_` and `goal_` IDs
are used in `../../when-ai-graders-disagree/data/`. No names, organizations, profiles, goal text or
internal IDs are released.

## ratings_panel1.csv — 560 rows (10 goals × 56 candidates)
| column | values |
|---|---|
| goal_id | `goal_01`..`goal_10` |
| cand_id | `cand_NNN` |
| grader_1, grader_2, grader_3 | `strong` / `plausible` / `poor` (each grader's own rating) |
| majority | majority of the three; a three-way split is `plausible` |
| planted | `planted_good` / `planted_poor` / `unplanted` |

Each goal's pool is the existing search's top 50 (`unplanted`) plus 3 `planted_good` and 3
`planted_poor` controls chosen by a separate reviewer from outside that top 50. "Good" means
`strong` or `plausible`.

## rankings.json — `{arm: {goal_id: {...}}}`
| field | meaning |
|---|---|
| order | the 50 `cand_id`s in the arm's order (the top ten are scored) |
| latency_ms | wall-clock time of the arm's own model call(s), one entry per trial; `[0]` for arms with no call |
| usd | (J, L1, L2, L3 only) measured cost per trial: provider token usage × list price |

Arms (all reorder the same 50 candidates):
| arm | what it is | trials/goal | in the post as |
|---|---|---|---|
| O0 | existing search order | – | "existing order" |
| O1 | Gemini 3.8 Flash, default thinking, all 50 cards, top 15 then existing order | 3 | "Gemini 3.8 Flash", 9.5 s |
| O2 | a retrieval-lane reorder (not in the post) | – | – |
| O3 | small ranking model alone, round 1 run (not in the post) | 3 | – |
| R1 | small ranker, then Gemini 3.8 Flash low on its top 15 (not in the post) | 5 | – |
| R2 | Gemini 3.8 Flash, thinking low, all 50 | 5 | "low thinking" |
| R3 | Gemini 3.8 Flash low, existing top 20 only (not in the post) | 5 | – |
| J | small ranking model alone (round 3 run) | 3 | "the small ranking model alone" |
| L1 | Gemini 3.5 Flash-Lite, thinking minimal, all 50 | 3 | "Gemini 3.5 Flash-Lite on all 50" |
| L2 | small ranker, then Gemini 3.5 Flash-Lite minimal on its top 15 | 3 | "two-step rerank" |
| L3 | Gemini 3.1 Flash-Lite, thinking budget 0, all 50 | 3 | "Gemini 3.1 Flash-Lite on all 50" |

The order scored is each goal's first trial. Latency for O1 is the median over the 9 scored goals of
each goal's median; for R2/J/L1/L2/L3 it is the median over all trials on all 10 goals (the original
scorers' definitions, `sorted(xs)[n // 2]`).

## planted_pairwise.json — `{arm: {goal_id: {"arm": x, "v0": y}}}`
For each goal, the arm reordered the 50 candidates plus the 6 planted controls (appended in a seeded
shuffle). `arm` is the fraction of the 9 (good, poor) planted pairs where the good one ranks higher;
`v0` is the same fraction for the existing search's own order (its full 200-deep run; plants beyond
200 tie last). This check uses no grader labels. Arms: R2, L2, L3.

## sweep_rankings.json — `{arm: {goal_id: {...}}}`
A later exploratory sweep (dozens of orderings, same pool, same labels), cited in the post's last
footnote. Fields: `order`, `latency_ms`, `usd`, `failed_trials`, and `planted_pairwise` (the arm's
pairwise score for that goal) on `.guard` entries. Arm names are `<kind>-<provider>_<model>`.
`.guard` entries are planted-control runs, not scored orderings.

## event_meta.json
Facts from the experiment record that the rows cannot carry: attendee count, list prices, documented
mean token usage for R2, spend.

## synthetic_sample.json
A fictional goal and 6 fictional candidate cards in the exact input shape `scripts/rerank_harness.py`
reads.
