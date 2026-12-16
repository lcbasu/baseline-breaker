#!/usr/bin/env bash
# Write read-only launchers that pin a run's seat homes, whatever started Band.
#   scripts/seat-launchers.sh <run>
# Band's jamd may run as a login item (launchd), so it does not inherit the env the
# app was opened with. Each seat's runtime command is one of these launchers instead:
# it exports the run's CLAUDE_CONFIG_DIR or CODEX_HOME and execs the real binary.
# They live outside the workspace so no seat can edit them.
set -euo pipefail
run="${1:?usage: seat-launchers.sh <run>}"
[[ "$run" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || { echo "bad run name" >&2; exit 2; }
dir="${HOME}/.bb-seats/${run}"
claude_bin="$(command -v claude)"; codex_bin="$(command -v codex)"
[[ -x "$claude_bin" && -x "$codex_bin" ]] || { echo "claude and codex must be on PATH" >&2; exit 1; }
claude_seats=(coordinator implementer spec-auditor)
for home in "${claude_seats[@]/#/${HOME}/.claude-bb-${run}-}" "${HOME}/.codex-bb-${run}"; do
  [[ -d "$home" ]] || { echo "$home missing: run scripts/seat-homes.sh ${run}" >&2; exit 1; }
done

[[ -d "$dir" ]] && chmod u+w "$dir" "$dir"/* 2>/dev/null || true
mkdir -p "$dir"
node_dir="$(dirname "$(command -v node)")" # codex is a Node script
write() { # name variable home real-binary
  cat >"${dir}/$1" <<EOF
#!/bin/sh
# Baseline Breaker seat launcher for run ${run}. Generated; do not edit.
export $2='$3'
export PATH='${node_dir}':"\$PATH"
exec '$4' "\$@"
EOF
}
for seat in "${claude_seats[@]}"; do
  write "claude-${seat}" CLAUDE_CONFIG_DIR "${HOME}/.claude-bb-${run}-${seat}" "$claude_bin"
  chmod 555 "${dir}/claude-${seat}"
  echo "${dir}/claude-${seat} -> CLAUDE_CONFIG_DIR=${HOME}/.claude-bb-${run}-${seat}"
done
write codex CODEX_HOME "${HOME}/.codex-bb-${run}" "$codex_bin"
chmod 555 "${dir}/codex"
chmod 555 "$dir"
echo "${dir}/codex -> CODEX_HOME=${HOME}/.codex-bb-${run}"
