#!/usr/bin/env bash
# Create the five factory seats as Band-owned local agents for one run.
#   scripts/create-seats.sh <run> [--dry-run]
# Reads Harness/Model/Effort from each mandates/<seat>.md header and stores the
# mandate as live-linked owner instructions. Seats run in the run's result repo,
# start through scripts/seat-launchers.sh launchers that pin the run's homes,
# use no Band library skills, and Claude seats run with --strict-mcp-config
# (only Band's relay) and no Skill tool (account-synced skills stay unused).
# Prereq: scripts/seat-homes.sh <run> and scripts/seat-launchers.sh <run>.
set -euo pipefail

run="${1:?usage: create-seats.sh <run> [--dry-run]}"
dry="${2:-}"
here="$(cd "$(dirname "$0")/.." && pwd)"
band="${BAND_BIN:-/Applications/Band.app/Contents/MacOS/band}"
ws="/Users/Shared/bb-${run}"
result="${ws}/band-work/result"
[[ -d "$result" ]] || { echo "missing $result: run scripts/seed-run.sh ${run} first" >&2; exit 1; }

# Seats start through read-only launchers that pin this run's homes (jamd may run
# under launchd and ignore the env Band was opened with).
launchers="${HOME}/.bb-seats/${run}"
for bin in claude-coordinator claude-implementer claude-spec-auditor codex; do
  grep -q "bb-${run}" "${launchers}/${bin}" 2>/dev/null \
    || { echo "missing ${launchers}/${bin}: run scripts/seat-launchers.sh ${run}" >&2; exit 1; }
done

owner="$("$band" whoami 2>/dev/null | grep -oE '@[a-z0-9._-]+' | head -1 | tr -d @)"
[[ -n "$owner" ]] || { echo "band whoami failed: sign in to Band first" >&2; exit 1; }

field() { sed -n "s/^$2: *//p" "$1" | head -1; }

for seat in ${SEATS:-coordinator implementer spec-auditor measurer reviewer}; do
  m="${here}/mandates/${seat}.md"
  harness="$(field "$m" Harness)"; model="$(field "$m" Model)"; effort="$(field "$m" Effort)"
  case "$harness" in
    "Claude Code") transport=claude-code-cli; launcher="${launchers}/claude-${seat}"; extra=(--claude-strict-mcp-config --claude-disallowed-tool Skill) ;;
    "Codex")       transport=codex-app-server; launcher="${launchers}/codex"; extra=()
                   # CODEX_MODEL / CODEX_EFFORT override the mandate (a ChatGPT login may not offer it)
                   model="${CODEX_MODEL:-$model}"; effort="${CODEX_EFFORT:-$effort}" ;;
    *) echo "unknown harness '$harness' in $m" >&2; exit 1 ;;
  esac
  name="$(tr '-' ' ' <<<"$seat" | awk '{for(i=1;i<=NF;i++) $i=toupper(substr($i,1,1)) substr($i,2)} 1')"
  args=(agent create --json --session "bb-${run}-${seat}"
    --handle "$seat" --name "$name" --description "Baseline Breaker ${name} seat (${run})"
    --cwd "$result" --transport "$transport"
    --spawn-command "$launcher" --runtime-auth subscription
    --runtime-model "$model" --runtime-effort "$effort"
    --git-author-name "$name" --git-author-email "${seat}@seats.invalid" ${extra[@]+"${extra[@]}"})
  # band refuses --instructions-file with --dry-run
  if [[ "$dry" == "--dry-run" ]]; then args+=(--dry-run); else args+=(--instructions-file "$m"); fi
  echo "== ${seat}: ${harness} ${model} ${effort}"
  if [[ "$dry" != "--dry-run" ]] && "$band" agent instructions show --as "${owner}/${seat}" >/dev/null 2>&1; then
    echo "exists: ${owner}/${seat} (skipped)"; continue
  fi
  "$band" "${args[@]}"
  if [[ "$dry" != "--dry-run" ]]; then
    "$band" agent skills none --as "${owner}/${seat}"
  fi
done
