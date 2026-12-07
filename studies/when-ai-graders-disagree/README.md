# Can you trust your LLM graders?

Data and code for the post `when-ai-graders-disagree` (Meshi blog, September 2026). Two panels of three
LLM graders rated the same 520 candidate-goal pairs. Each panel looked consistent on its own, but they
gave the same good-or-poor label to only 56.3% of pairs, against 44.5% expected by chance. The second
panel called 83% of the pairs good; the first, 42%.

```
python3 -I scripts/reproduce_metrics.py   # recomputes every number in the post; stdlib only, no network
```

## The two panels

| | Panel 1 | Panel 2 |
|---|---|---|
| used for | the LLM rerank test (`../llm-rerank-event-matches/`) | a separate retrieval test |
| graders | 3 fresh, tool-less Sonnet-class sessions | 3 fresh, tool-less Sonnet-class sessions |
| what a grader saw | short card: role, org, first 600 chars of summary, up to 2 goals | full public profile: summary, role, all goals, traits, career |
| batch | 22 / 25 / 28 candidates per call | 8 per call |
| scale | strong / plausible / poor on mutual worth | strong / plausible / poor, benefit required in both directions, plus member- and candidate-benefit flags |
| pool per goal | existing top 50 + 3 planted good + 3 planted poor (56) | union of three systems' top 50 + 2 planted good (81–101) |
| planted gate | majority must get all 6 right | every grader must rate both controls good with both benefit flags |
| profile snapshot | Oct 2 | Oct 6 (a later snapshot) |
| goals passing the gate | 9 of 10 | 9 of 10 |

Prompts: `prompts/panel1_grader_prompt.txt`, `prompts/panel2_grader_prompt.txt`. In both, the label is
the majority of 3 graders (three-way split = plausible) and good = strong or plausible. Graders never
saw which system produced which candidate.

## Method

1. **Within-panel agreement.** Fleiss' κ over the 3 graders and 3 categories, over each panel's full
   pool: Panel 1 0.60 (560 pairs), Panel 2 0.70 (910 pairs). These came from each panel's own run.
2. **Cross-panel agreement**, computed after both panels finished, on the 520 pairs both rated. Cohen's κ
   between the two majority labels, binary (good/poor) and 3-class. 95% interval from 10,000 bootstrap
   resamples of the 520 pairs (seed 20261116, percentile method).
3. **Random-order baseline per panel.** The expected good count in a random top ten drawn from each
   goal's existing top 50, summed over the 9 goals that passed Panel 1's gate.

## Results (all recomputed by `scripts/reproduce_metrics.py`)

|  | Panel 2 good | Panel 2 poor | total |
|---|---|---|---|
| **Panel 1 good** | 211 | 6 | 217 (42%) |
| **Panel 1 poor** | 221 | 82 | 303 |
| total | 432 (83%) | 88 | 520 |

- Binary agreement 56.3% vs 44.5% by chance: κ = 0.21, 95% CI 0.16–0.27.
- 3-class agreement 43.8% vs 27.8% by chance: κ = 0.22.
- Random top ten: 74 of 90 good under Panel 2's labels, about 37 under Panel 1's. Under Panel 2, a
  random order already fills most slots with "good" people, so its labels cannot separate orderings.

## Why internal consistency is not enough

High within-panel κ only says the three graders share a reading of the rubric and inputs. Both panels
used the same model family, so their graders largely agree with each other by construction. The two
panels differed in what they saw (short card vs full profile), how the rubric was worded (mutual worth
vs explicit two-way benefit) and how many candidates shared a call. Those choices moved the base rate
of "good" from 42% to 83%, and no within-panel statistic could detect that. The disagreement is almost
all one-way (221 vs 6), which points at a shift in threshold rather than random noise.

We do not know which panel is "right"; there are no human or outcome labels.

## Reporting checklist for grader-scored results

- Report the panel's base rate: the share of all graded candidates it calls good.
- Report what a random order scores on the same labels, next to every system's score.
- Report within-panel agreement **and** say it does not validate the panel.
- If you can, have a second panel with different inputs or rubric grade an overlapping sample, and
  report cross-panel κ with an interval.
- Gate goals on planted controls chosen independently of the graders.
- Show the result with a check that uses no grader labels (for example, planted good-above-poor pairs).

## Caveats

- One event, 10 inferred goals, LLM labels only.
- Panels differ in several ways at once (inputs, rubric, batch size, pool, snapshot date); this study
  cannot separate their effects.
- The within-panel κ values are Fleiss' κ over all three categories on each panel's full pool. The
  cross-panel κ values are Cohen's κ between majority labels on the 520 shared pairs.

## Files

```
prompts/panel1_grader_prompt.txt   Panel 1 system + user prompt and card format
prompts/panel2_grader_prompt.txt   Panel 2 rubric, packet shape, control picker
data/overlap_pairs.csv             520 shared pairs: 3 votes + majority per panel
data/panel1_pool.csv               Panel 1 full pool (560), with planted flags
data/panel2_pool.csv               Panel 2 full pool (910), with benefit flags and planted flags
data/baseline_top50.json           existing search's top 50 per goal (for the random baseline)
data/SCHEMA.md                     field definitions
scripts/reproduce_metrics.py       verifies every number in the post
```

## Privacy

Every person and goal is replaced by an anonymous id shared with the rerank study. Names, the event,
organizations, profiles, goal text, grader reasons and internal ids are withheld. The id mapping is kept
privately and is not part of this release.
