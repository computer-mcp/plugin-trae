#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
output=${1:-dist}
receipt=$(python3 -B scripts/build_package.py "$output")
printf '%s\n' "$receipt" > "$output/package-receipt.json"
TRAE_TEST_ARCHIVE="$output/trae.zip" PYTHONDONTWRITEBYTECODE=1 \
    python3 -m unittest discover -s tests -p 'test_*.py'
