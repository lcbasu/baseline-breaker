#!/usr/bin/env bash
# Start Band Desktop so every seat it runs uses the run's own Claude Code and Codex homes.
#
#   scripts/band-isolated.sh <run-name>
#
# Band's "Use my Claude setup" inherits the Claude home in the daemon's environment.
# Launching the app with CLAUDE_CONFIG_DIR and CODEX_HOME set points that inheritance at
# the empty run homes instead of ~/.claude and ~/.codex. Verify it took effect with
# `bb isolation --after-run` once a seat has worked (see docs/run-plan.html).
set -euo pipefail

BAND_APP="${BAND_APP:-Band}"

[[ $# -eq 1 && "$1" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || {
  echo "usage: $0 <run-name>" >&2
  exit 2
}
run="$1"
claude_home="$HOME/.claude-bb-$run"
codex_home="$HOME/.codex-bb-$run"

for home in "$claude_home" "$codex_home"; do
  [[ -d "$home" ]] || {
    echo "$home is missing: run scripts/seat-homes.sh $run first." >&2
    exit 1
  }
done

# A daemon that is already running keeps the environment it started with.
if pgrep -x jamd >/dev/null || pgrep -f "/${BAND_APP}.app/" >/dev/null; then
  echo "Band Desktop or its daemon (jamd) is running. Quit Band from its menu bar icon," >&2
  echo "check 'pgrep -x jamd' prints nothing, then run this again." >&2
  exit 1
fi

open -n -a "$BAND_APP" --env "CLAUDE_CONFIG_DIR=$claude_home" --env "CODEX_HOME=$codex_home"
echo "Started $BAND_APP with CLAUDE_CONFIG_DIR=$claude_home and CODEX_HOME=$codex_home"
