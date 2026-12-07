# Does an LLM rerank beat your search order?

Data and code for the post `llm-rerank-event-matches` (Meshi blog, October 2026). At one 366-person
professional event, a language model reordering each goal's 50 candidates put good people in 88 of the
90 top-ten slots, against 49 for the existing search order. A two-step version kept most of the gain
for about $1.25 per 1,000 searches.

```
python3 -I scripts/reproduce_metrics.py   # recomputes every number in the post; stdlib only, no network
```

## Design

- **Population.** One event, 366 attendees. Ten member goals, all inferred by Meshi's pipeline rather
  than typed by members. For each goal, the candidate set is the existing search's top 50.
- **Labels.** Three LLM graders (fresh, tool-less sessions of a Sonnet-class model) rated every
  candidate in the pool `strong`, `plausible` or `poor` on mutual worth. Each grader had its own seeded
  shuffle and batch size (22, 25, 28), never saw another grader's output, and never saw any ranking.
  Label = majority of 3; a three-way split counts as plausible; good = strong or plausible.
  Prompt: `prompts/grader_prompt.txt`.
- **Planted-control gate.** Before grading, a separate reviewer (an Opus-class model) that saw full
  profiles and no rankings picked 3 clearly good and 3 clearly poor people per goal from outside the
  top 50. They were mixed into the pool unmarked. A goal counts only if the majority label gets all six
  right. 9 of 10 passed; the tenth missed one planted good person and is excluded from the totals.
- **Scoring.** Good people in the top ten, summed over the 9 scored goals (max 90). The pool is closed:
  every arm reorders the same 50 labeled people, so any new ordering is scored for free.

## Pre-registered pass bar (fixed before any rerank ran)

An arm replaces the existing order only if it
1. beats the existing order's top-ten good count on at least 70% of scored goals,
2. is worse on at most 1 scored goal, and
3. adds at most 1 s of median latency (the arm's own model call, measured from a laptop).

Round 2 (low thinking) and its amendment were pre-registered before any round-2 call. Round 3 (cost
arms, including the two-step) was **exploratory**, designed after the first two rounds to answer a
cost question; it used the same labels, gate and scorer.

## Rerank architectures

- **One step (O1, R2, L1, L3).** One LLM call per search: the member's role, organization, goal and
  profile, plus 50 short cards (role, organization, first 350 characters of the summary, up to two
  goals). The model returns its top 15 ids (`prompts/rerank_prompt.txt`); the rest keep the existing
  order. Candidates are sent as `c1..c50`, so no internal id reaches the model.
- **Two step (L2).** A small, fast hosted ranking model (jev-1.13.0, one yes/no-probability question
  per candidate) orders all 50; Gemini 3.5 Flash-Lite with minimal thinking reorders its top 15.

`scripts/rerank_harness.py` is a cleaned, standalone port of the one-step call (and the second stage
of the two-step). Try it on fictional data with
`python3 -I scripts/rerank_harness.py data/synthetic_sample.json --dry-run`.

## Results (all recomputed by `scripts/reproduce_metrics.py`)

| arm | good in top ten (of 90) | beats / worse (9 goals) | median latency | $ per 1,000 searches |
|---|---|---|---|---|
| existing order | 49 | – | – | – |
| random order of the same 50 (expected) | ~37 | – | – | – |
| Gemini 3.8 Flash, default thinking | 88 | 9 / 0 | 9.5 s | not measured |
| Gemini 3.8 Flash, low thinking | 87 | 8 / 0 | 1,208 ms | ~4.60 |
| Gemini 3.5 Flash-Lite, all 50 | 76 | 8 / 1 | 941 ms | 1.96 |
| Gemini 3.1 Flash-Lite, all 50 | 77 | 7 / 0 | 911 ms | 1.62 |
| small ranking model alone | 68 | 6 / 1 | 172 ms | 0.44 |
| **two-step** | **78** | **8 / 0** | **1,036 ms** | **1.25** |

- Planted-control check (no grader labels): over the 9 good×poor planted pairs per goal, the existing
  order put the good one first 81.5% of the time, the low-thinking rerank 97.5%.
- All 10 goals, including the one that failed the gate: existing order 53, LLM rerank 95 (of 100).
- A later sweep of 61 more orderings on the same pool (`data/sweep_rankings.json`) peaked at 82; none
  beat the two-step on a two-sided sign test over the 9 goals.
- No pre-registered arm passed all three bars. Gemini 3.1 and 3.5 Flash-Lite on all 50 clear them
  in round 3, which was exploratory, but they find fewer good people than the two-step.

## Caveats

- **One event, LLM labels only.** No member feedback. All labels come from LLM graders reading the same
  kind of short card the reranker reads, so they may share a style of judgment. The planted-control
  check, chosen from full profiles by a different model, is the only label-free evidence.
- **The graders' generosity matters.** A second, independent grader panel on overlapping pairs
  disagreed sharply with this one; see `../when-ai-graders-disagree/`.
- **Latency was measured from a laptop**, warm, around a single HTTPS request; not from a server.
- **Low-thinking cost is approximate.** Per-call usage rows for that arm were not saved. Its cost uses
  the documented mean usage (about 5,800 input and 70 output tokens) at list price, which gives
  $4.61 per 1,000; the post rounds to "about $4.60". The other costs are means of saved per-call
  measurements (30 calls per arm).
- **Not recoverable from the released data:** the planted controls' positions in the existing search's
  200-deep run (used for its 81.5% baseline) and the arms' raw outputs. The per-goal pairwise scores are
  released in `data/planted_pairwise.json`.
- Model names are the provider's model ids at the time (October 2026). Prices are October 2026 list
  prices.

## Files

```
prompts/rerank_prompt.txt          rerank prompt template ({{n}} = 15 for every arm in the post)
prompts/rerank_prompt_round1.txt   the frozen round-1 version (identical with n = 15)
prompts/grader_prompt.txt          grader system + user prompt and card format
data/ratings_panel1.csv            per-grader ratings, majority, planted flag
data/rankings.json                 per-arm orders, latencies, costs
data/planted_pairwise.json         label-free planted check per goal
data/sweep_rankings.json           later exploratory sweep
data/event_meta.json               facts the rows cannot carry (attendee count, prices, spend)
data/synthetic_sample.json         fictional input in the harness format
data/SCHEMA.md                     field definitions
scripts/reproduce_metrics.py       verifies every number in the post
scripts/rerank_harness.py          standalone rerank call
```

## Privacy

Every person and goal is replaced by an anonymous id (`goal_01`, `cand_001`). The event name, names,
organizations, profiles, goal text, grader reasons and internal ids are withheld. The id mapping is kept
privately and is not part of this release.
