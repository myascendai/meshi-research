#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "=== 1/5: search-api-benchmark ==="
(cd "$ROOT/studies/search-api-benchmark" && python3 scripts/reproduce_metrics.py)

echo ""
echo "=== 2/5: small-model-identity-triage ==="
(cd "$ROOT/studies/small-model-identity-triage" && python3 scripts/reproduce_metrics.py)

echo ""
echo "=== 3/5: llm-rerank-event-matches ==="
(cd "$ROOT/studies/llm-rerank-event-matches" && python3 scripts/reproduce_metrics.py)

echo ""
echo "=== 4/5: when-ai-graders-disagree ==="
(cd "$ROOT/studies/when-ai-graders-disagree" && python3 scripts/reproduce_metrics.py)

echo ""
echo "=== 5/5: json-or-xml-for-tool-calls ==="
(cd "$ROOT/studies/json-or-xml-for-tool-calls" && python3 analysis/reproduce.py && python3 -m unittest discover -s . -p 'test_*.py' -t .)

echo ""
echo "ALL 5 STUDIES + 60 UNIT TESTS PASSED."
