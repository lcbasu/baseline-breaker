#!/usr/bin/env bash
# Install the event harness into the run's kickoff kit, as the participant guide's
# "Prepare" section does: Python 3.12 venv, harness requirements, Playwright Chromium.
#
#   scripts/kit-venv.sh <run-name> [workspace-root]
set -euo pipefail

[[ $# -ge 1 && $# -le 2 && "$1" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || {
  echo "usage: $0 <run-name> [workspace-root]" >&2
  exit 2
}
kit="${2:-/Users/Shared}/bb-$1/starfield-buildathon-2026"
[[ -d "$kit" ]] || { echo "$kit is missing: run scripts/seed-run.sh $1 first." >&2; exit 1; }
docker info >/dev/null 2>&1 || { echo "Docker is not running: start Docker Desktop first." >&2; exit 1; }

cd "$kit"
python3.12 -m venv .venv
.venv/bin/python -m pip install --quiet -r harness/requirements.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m harness --help >/dev/null
echo "Harness ready: $kit/.venv/bin/python -m harness"
