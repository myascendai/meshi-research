# meshi-research

Open-source evaluation harnesses, anonymized row-level datasets, prompts, methodologies, and zero-dependency reproduction scripts for Meshi's engineering and empirical blog posts ([meshi.io/blog](https://meshi.io/blog)).

Every published metric, table, confidence interval, and figure across our five standalone empirical studies reproduces locally from the files in this repository using only the Python standard library (no network calls, no API keys, no paid inference).

## Studies

| Study | Blog Post | Directory | Key Finding | Reproduce |
|---|---|---|---|---|
| **Retrospective** | [One Year of Agentic Engineering: A retrospective](https://meshi.io/blog/year-of-agentic-engineering) | *(synthesizes the studies below)* | Agentic engineering shifts the bottleneck from writing code to defining and auditing the evals agents climb. | `./scripts/reproduce_all.sh` |
| **Search API Benchmark** | [Which search API actually finds the right person?](https://meshi.io/blog/which-search-api-finds-the-right-person) | [`studies/search-api-benchmark/`](studies/search-api-benchmark/) | Exa and Google tied near 90% on known profiles, but every engine ranked a profile first on ≥62.5% of no-profile searches (Exa & Parallel: 100%). | `python3 studies/search-api-benchmark/scripts/reproduce_metrics.py` |
| **Small-Model Identity Triage** | [Can a 150M model take load off Gemini?](https://meshi.io/blog/small-model-goes-first) | [`studies/small-model-identity-triage/`](studies/small-model-identity-triage/) | After auditing noisy ground-truth labels, Ettin-150M (~$8 training, 74 ms CPU) in front of Gemini matched more people on DEV/CAL and cut Gemini spend 59%–65%. | `python3 studies/small-model-identity-triage/scripts/reproduce_metrics.py` |
| **LLM Reranking** | [Does an LLM rerank beat your search order?](https://meshi.io/blog/llm-rerank-event-matches) | [`studies/llm-rerank-event-matches/`](studies/llm-rerank-event-matches/) | LLM reranking lifted top-10 good matches from 49/90 to 88/90 (at 9.5 s median); a two-step cascade kept 78/90 for ~$1.25 / 1,000 searches (1.04 s). | `python3 studies/llm-rerank-event-matches/scripts/reproduce_metrics.py` |
| **LLM Grader Reliability** | [Can you trust your LLM graders?](https://meshi.io/blog/when-ai-graders-disagree) | [`studies/when-ai-graders-disagree/`](studies/when-ai-graders-disagree/) | Two internally consistent 3-grader panels (Fleiss' κ 0.60 & 0.70) agreed on only 56.3% of 520 shared pairs (κ = 0.21); the generous panel gave a random order 74/90. | `python3 studies/when-ai-graders-disagree/scripts/reproduce_metrics.py` |
| **JSON vs. XML Tool Calls** | [JSON or XML for tool calls?](https://meshi.io/blog/json-or-xml-for-tool-calls) | [`studies/json-or-xml-for-tool-calls/`](studies/json-or-xml-for-tool-calls/) | Output × environment format interaction outweighed main effects and flipped sign by model; client response-channel parsing caused 680 of 682 failures on one model. *(Also maintained as standalone archive [tommyyzhao/json-xml-tool-calls](https://github.com/tommyyzhao/json-xml-tool-calls).)* | `python3 studies/json-or-xml-for-tool-calls/analysis/reproduce.py` |

## Reproduce everything

Requires Python 3.10+ (standard library only; no network calls):

```bash
./scripts/reproduce_all.sh
```

This runs all five study reproduction scripts plus the 60 unit tests in `studies/json-or-xml-for-tool-calls/` and exits non-zero if any published figure drifts.

## Privacy & Anonymization Policy

Four of the five empirical studies (`search-api-benchmark`, `small-model-identity-triage`, `llm-rerank-event-matches`, `when-ai-graders-disagree`) were originally run on real Meshi / event records. Before open-source release:

- **All personally identifying information was removed.** No real person names, LinkedIn profile URLs or slugs, company/organization names, event names, emails, profile biographies, member goals, raw model transcripts containing user details, or internal user UUIDs appear anywhere in this repository.
- **Row-level reproducibility is preserved via anonymous IDs.** Every entity is replaced with a sequential anonymous identifier (`pos_001`, `cand_001`, `person_00001`, etc.) paired only with numerical scores, categorical verdicts/outcomes, rank positions, latencies, and token/cost telemetry—sufficient to recompute every published statistic, table, confidence interval, and bootstrap test verbatim.
- **Fictional synthetic samples** (`synthetic_sample.json` / `synthetic_sample.jsonl`) are included in each study so the standalone harnesses can be dry-run or executed end-to-end without private data.
- `json-or-xml-for-tool-calls` used 100% synthetic stateful workflow templates, so its complete frozen task corpus and literal gold answers are included verbatim.

## Repository Layout

```text
meshi-research/
├── README.md
├── CITATION.cff
├── LICENSE                  # MIT License (code)
├── LICENSE-DATA             # CC BY 4.0 (data, prompts, figures, docs)
├── scripts/
│   └── reproduce_all.sh     # Runs all 5 study verifiers + frozen unit tests
└── studies/
    ├── search-api-benchmark/
    ├── small-model-identity-triage/
    ├── llm-rerank-event-matches/
    ├── when-ai-graders-disagree/
    └── json-or-xml-for-tool-calls/
```

## Licenses

- **Code** (`*.py`, `*.ts`, `*.js`, `*.sh`): [MIT License](LICENSE).
- **Data, prompts, rubrics, figures, and documentation**: [CC BY 4.0](LICENSE-DATA).

## Citation

Each individual blog post includes a copyable BibTeX citation at [meshi.io/blog](https://meshi.io/blog). To cite this repository as a whole (or see [`CITATION.cff`](CITATION.cff)):

```bibtex
@misc{zhao2026meshiresearch,
  author       = {Zhao, Thomas},
  title        = {Meshi Research: Benchmarks, Evaluation Data, and Reproduction Scripts},
  year         = {2026},
  howpublished = {GitHub},
  url          = {https://github.com/myascendai/meshi-research}
}
```
