#!/usr/bin/env bash
# Prove every live seat process uses the run's own homes (reads process env only).
#   scripts/check-seat-env.sh <run> [expected-count]
# Exit 1 if any Claude/Codex runtime under jamd lacks the run's CLAUDE_CONFIG_DIR /
# CODEX_HOME, or if fewer than expected-count seat processes are running.
set -euo pipefail
run="${1:?usage: check-seat-env.sh <run> [expected-count]}"
want="${2:-0}"
claude_prefix="${HOME}/.claude-bb-${run}-"; codex_home="${HOME}/.codex-bb-${run}"
bad=0; seen=0
for jamd in $(pgrep -x jamd); do
  for pid in $(pgrep -P "$jamd"); do
    cmd="$(ps -o command= -p "$pid" 2>/dev/null || true)"
    case "$cmd" in
      *claude*--print*) var=CLAUDE_CONFIG_DIR; pat="${claude_prefix}[a-z-]*" ;;
      *codex*app-server*) var=CODEX_HOME; pat="${codex_home}" ;;
      *) continue ;;
    esac
    seen=$((seen + 1))
    got="$(ps eww -p "$pid" | tr ' ' '\n' | grep -E "^${var}=${pat}\$" || true)"
    if [[ -n "$got" ]]; then
      echo "ok   pid ${pid} ${got}"
    else
      echo "LEAK pid ${pid} lacks ${var}=${pat}: ${cmd:0:80}"; bad=1
    fi
  done
done
(( seen >= want )) || { echo "only ${seen} seat process(es) running, expected ${want}"; bad=1; }
exit "$bad"
