# Data schema

All IDs are anonymous and shared with `../../llm-rerank-event-matches/data/`: `goal_01`..`goal_10`
(experiment order) and `cand_NNN` (random numbering of the 298 attendees in any released pool). No
names, organizations, profiles, goal text, grader reasons or internal IDs are released.
"Good" means `strong` or `plausible`. Each panel's label is the majority of its 3 graders; a
three-way split counts as `plausible`.

## overlap_pairs.csv — 520 rows
The (goal, candidate) pairs both panels rated. Row order is the order the original analysis iterated,
which the seeded bootstrap depends on; do not sort it before reproducing the interval.

| column | values |
|---|---|
| goal_id, cand_id | anonymous IDs |
| p1_grader_1..3 | Panel 1 votes: `strong` / `plausible` / `poor` |
| p1_majority | Panel 1 label |
| p2_grader_1..3 | Panel 2 votes |
| p2_majority | Panel 2 label |

## panel1_pool.csv — 560 rows (10 goals × 56)
Panel 1's full pool: the existing search's top 50 per goal plus 6 planted controls.
Columns: `goal_id, cand_id, grader_1, grader_2, grader_3, majority, planted`
(`planted_good` / `planted_poor` / `unplanted`). Identical to the rerank study's `ratings_panel1.csv`.

## panel2_pool.csv — 910 rows (81 to 101 per goal)
Panel 2's full pool: the union of three systems' top 50 plus its own 2 planted good controls per goal.
Columns: `goal_id, cand_id, grader_1..3, majority, member_benefit_1..3, candidate_benefit_1..3, planted`.
`member_benefit_k` / `candidate_benefit_k` are grader k's `true`/`false` judgment that the meeting
benefits the member / the candidate. `planted` is `planted_good` or `unplanted` (no planted poor).

## baseline_top50.json — `{goal_id: [50 cand_ids]}`
The existing search's top 50 per goal, in order. The "random top ten" figure is the expected good
count in ten slots drawn uniformly from these 50, summed over the 9 goals that passed Panel 1's gate.
