#!/usr/bin/env bash
# Run the Vireo Python test suite (same as CI).
#   scripts/test.sh            full suite
#   scripts/test.sh -k crypto  any extra pytest arguments are passed through
# Opt-in suites: VIREO_INTEGRATION=1 (Redis/WS/gRPC), VIREO_INTEROP=1 (Rust/TS),
# VIREO_LLM_TESTS=1 (live LLM, see tests/llm/).
set -euo pipefail
cd "$(dirname "$0")/.."

python3 -c "import pytest" 2>/dev/null || pip3 install -r requirements.txt

echo "== full suite"
python3 -m pytest -q "$@"

echo "== wire/crypto tests with asserts stripped (python -O)"
python3 -O -m pytest -q tests/unit tests/conformance tests/interop

echo "== module import check (no new failures allowed)"
python3 scripts/import_check.py
