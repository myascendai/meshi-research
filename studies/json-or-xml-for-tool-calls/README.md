# json-xml-tool-calls

Code and data for **"JSON or XML for Serialized Tool Calls? Format Effects Are Model-Specific, and Client Parsing Can Dominate Them"** (Thomas Zhao, 2026).

The study crosses the output encoding a model is asked to write (JSON or XML) with the encoding of the environment it reads (initial state, tool results, retry feedback), plus a requested-schema JSON control, on 48 synthetic stateful workflow templates (96 cases, 480 workflows per model). Three models were tested: GPT-6 Luna, GLM-5.3 and Muse Spark 1.3 Contributor. Scoring is deterministic against literal gold.

## Reproduce the paper's numbers

```
python3 analysis/reproduce.py
```

Standard library only, no network or model calls. It rebuilds Table 1, all nine contrasts with 95% and Bonferroni intervals (whole-template, family-stratified bootstrap, 10,000 draws, seed 20261028), and every failure-mode count, and asserts that they match the stored tables and the paper.

Figures (needs matplotlib):

```
python3 analysis/make_figures.py data/tables analysis/recompute_output.txt figures
```

## Contents

| Path | What it is |
|---|---|
| `json_xml_v6/` | The frozen study source: task corpus (`tasks.py`, `cases.json`), literal gold (`gold.json`), strict codec (`codec.py`), environment renderer, prompts, trial controller, judge, analysis module, contracts, and their unit tests |
| `SOURCE_PINS.tsv` | SHA-256 of every file as frozen for collection and as released. Six files differ only in prose or docstrings (internal environment names and a local path removed); no task, rule, gold or executable code changed |
| `data/outcomes.csv` | One graded row per planned main-panel workflow (1,920 rows; 480 Kimi K3 rows are `unstarted`) |
| `data/generations.csv` | One parse record per main-panel generation (4,436 rows): recorded parse result, error class, response phase pattern, and the phase-aware (final-only) re-parse result. No model text |
| `data/tables/` | The study's stored aggregate, contrast and usage tables, by collection (`original` = GPT-6 Luna, GLM-5.3, Kimi K3; `muse`) |
| `analysis/reproduce.py` | Recomputes every number from `data/` |
| `analysis/recompute.py`, `analysis/recompute_output.txt` | The script that derived `data/outcomes.csv`, `data/generations.csv` and the paper's new numbers from the private raw-response archives, and its full output. It needs those archives, which are not released |
| `analysis/make_figures.py`, `figures/` | Paper figures (PDF and PNG) |

## Running the frozen tests

```
python3 -m unittest discover -s . -p 'test_*.py' -t .
```

Some docstrings say a module should run only on the execution host. That was a process rule during the study (the gold author's machine never ran the judge against gold), not a technical requirement; all 60 tests run anywhere.

## Not included

Raw model responses, request logs and the collection client are not released. The client contained deployment-specific configuration; its request construction is described in Section 4 of the paper.

## Licenses

Code (`json_xml_v6/*.py`, `analysis/`) is under the MIT License (`LICENSE`). Data (`data/`, `json_xml_v6/cases.json`, `json_xml_v6/gold.json`, `json_xml_v6/human_review.json`, `figures/`) and documentation are under CC BY 4.0 (`LICENSE-DATA`).

## Citation

Zhao, T. (2026). JSON or XML for Serialized Tool Calls? Format Effects Are Model-Specific, and Client Parsing Can Dominate Them. arXiv preprint (identifier to be added).
