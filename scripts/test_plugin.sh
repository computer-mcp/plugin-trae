#!/bin/sh
set -eu
cd "$(dirname "$0")/.."

host_smoke=false
if [ "${1-}" = --plugin-only ]; then
    shift
elif [ "$(uname -s)" = Darwin ]; then
    host_smoke=true
    : "${COMPUTER_MCP_TEST_HOST:?Provision the pinned Host smoke fixture for macOS validation}"
    if [ ! -f "$COMPUTER_MCP_TEST_HOST/verify-package.py" ]; then
        printf '%s\n' 'The provisioned Host smoke fixture is missing verify-package.py.' >&2
        exit 1
    fi
fi

output=${1:-dist}
receipt=$(python3 -B scripts/build_package.py "$output")
printf '%s\n' "$receipt" > "$output/package-receipt.json"
TRAE_TEST_ARCHIVE="$output/trae.zip" PYTHONDONTWRITEBYTECODE=1 \
    python3 -m unittest discover -s tests -p 'test_*.py'

if [ "$host_smoke" = true ]; then
    host_revision=$(cat .github/computer-mcp-host.sha)
    python=$(python3 -B -c 'from pathlib import Path; import sys; print(Path(sys.executable).resolve())')
    fixture=$(mktemp -d)
    trap 'rm -rf "$fixture"' EXIT
    # The Host inspects the vendor shebang using its isolated search path.
    {
        printf '#!%s\n' "$python"
        tail -n +2 tests/Fixtures/acp.py
    } > "$fixture/traecli"
    chmod 755 "$fixture/traecli"
    python3 "$COMPUTER_MCP_TEST_HOST/verify-package.py" \
        --host-revision "$host_revision" --archive "$output/trae.zip" \
        --case tests/Fixtures/host-smoke.json \
        --bind python-runtime "$python" --bind trae-cli "$fixture/traecli"
fi
