#!/usr/bin/env bash
# Create empty Claude Code and Codex homes for one factory run.
#
#   scripts/seat-homes.sh <run-name>
#
# The homes are ~/.claude-bb-<run> and ~/.codex-bb-<run>: fresh for every run, so no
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

claude_home="$HOME/.claude-bb-$run"
codex_home="$HOME/.codex-bb-$run"

for home in "$claude_home" "$codex_home"; do
  if [[ -e "$home" ]]; then
    echo "$home already exists. Pick a new run name: a submitted run starts from empty homes." >&2
    exit 1
  fi
done

mkdir -p "$claude_home" "$codex_home"
chmod 700 "$claude_home" "$codex_home"

cat <<NEXT
Created:
  CLAUDE_CONFIG_DIR=$claude_home
  CODEX_HOME=$codex_home

Next, sign each home in with your own subscription (you type the login, not a script):
  CLAUDE_CONFIG_DIR=$claude_home claude      then /login, then /exit
  CODEX_HOME=$codex_home codex login

Then start Band Desktop with these homes:
  scripts/band-isolated.sh $run
NEXT
