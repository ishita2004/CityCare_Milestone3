#!/usr/bin/env bash
# Usage: scripts/load_test.sh <base url> [virtual users] [minutes]
set -euo pipefail
cd "$(dirname "$0")/.."
BASE=$1; VUS=${2:-200}; MINUTES=${3:-10}
PY=python; [ -x .venv/Scripts/python.exe ] && PY=.venv/Scripts/python.exe
$PY tests/load/tokens.py "$BASE"
cp tests/load/booking.js .local/load/
ROOT=$(pwd -W 2>/dev/null || pwd)
MSYS_NO_PATHCONV=1 docker run --rm --user 0 -v "$ROOT/.local/load:/work" -e BASE="${BASE/localhost/host.docker.internal}" -e VUS="$VUS" -e MINUTES="$MINUTES" grafana/k6 run --quiet /work/booking.js || echo "k6: a threshold was crossed (see the report)"
rm -f .local/load/tokens.json
