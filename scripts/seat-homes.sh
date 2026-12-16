#!/usr/bin/env bash
# Create empty Claude Code and Codex homes for one factory run.
#
#   scripts/seat-homes.sh <run-name>
#
# The homes are ~/.claude-bb-<run>-<seat> (one per Claude seat, each signed in to its
# own subscription so one 5-hour session limit cannot stall the run) and
# ~/.codex-bb-<run>: fresh for every run, so no
# memory, hook, skill or instruction file from your own setup or an earlier run reaches
# a seat. The names start with .claude and .codex because the event's `harness usage`
# only reads session logs from homes named that way.
set -euo pipefail

usage() {
  echo "usage: $0 <run-name>   (letters, digits and dashes, e.g. practice1 or final)" >&2
  exit 2
}

[[ $# -eq 1 ]] || usage
run="$1"
[[ "$run" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || usage

claude_seats=(coordinator implementer spec-auditor)
claude_homes=()
for seat in "${claude_seats[@]}"; do claude_homes+=("$HOME/.claude-bb-$run-$seat"); done
codex_home="$HOME/.codex-bb-$run"

for home in "${claude_homes[@]}" "$codex_home"; do
  if [[ -e "$home" ]]; then
    echo "$home already exists. Pick a new run name: a submitted run starts from empty homes." >&2
    exit 1
  fi
done

mkdir -p "${claude_homes[@]}" "$codex_home"
chmod 700 "${claude_homes[@]}" "$codex_home"

echo "Created: ${claude_homes[*]} $codex_home"
echo "Next, sign each in (you pick the account; use a different Claude account per seat):"
for home in "${claude_homes[@]}"; do echo "  CLAUDE_CONFIG_DIR=$home claude auth login --claudeai"; done
echo "  CODEX_HOME=$codex_home codex login"
echo "Then: scripts/seat-launchers.sh $run && scripts/create-seats.sh $run"
