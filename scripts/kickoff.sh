#!/usr/bin/env bash
# Add the five seats to an existing room and post the dispatch to @coordinator.
#   scripts/kickoff.sh <run> <room-id> <toy|exposure>
# Create the empty room in Band Desktop first (Band has no CLI for a human's new room).
set -euo pipefail
run="${1:?run}"; room="${2:?room id (band room list)}"; track="${3:?toy|exposure}"
here="$(cd "$(dirname "$0")/.." && pwd)"
band="${BAND_BIN:-/Applications/Band.app/Contents/MacOS/band}"
ws="/Users/Shared/bb-${run}"
case "$track" in toy) src="$here/dispatch/toy.txt" ;; exposure) src="$here/dispatch/dispatch.txt" ;; *) echo "track?" >&2; exit 1 ;; esac
owner="$("$band" whoami 2>/dev/null | grep -oE '@[a-z0-9._-]+' | head -1 | tr -d @)"
id_of() { "$band" status --as "${owner}/$1" --json 2>/dev/null | python3 -c 'import sys,json;print(json.load(sys.stdin)["data"]["peer"]["agent_id"])' 2>/dev/null || true; }
coord=""
for seat in coordinator implementer spec-auditor measurer reviewer; do
  id="$(id_of "$seat")"; [[ -n "$id" ]] || { echo "no agent id for ${seat}" >&2; exit 1; }
  "$band" room add "$room" "$id" >/dev/null && echo "added ${seat} ${id}"
  [[ "$seat" == coordinator ]] && coord="$id"
done
msg="$(sed "s#<WORKSPACE>#${ws}#g" "$src")"
grep -q '<WORKSPACE>' <<<"$msg" && { echo "unrendered placeholder" >&2; exit 1; }
"$band" room send "$room" "$msg" --mention "$coord"
echo "dispatch posted to @coordinator in room ${room} at $(date -u +%FT%TZ)"
# Seats spawn on their first message: prove the coordinator's process is isolated.
for _ in $(seq 1 30); do
  "$here/scripts/check-seat-env.sh" "$run" 1 >/dev/null 2>&1 && { "$here/scripts/check-seat-env.sh" "$run" 1; exit 0; }
  "$here/scripts/check-seat-env.sh" "$run" 1 2>/dev/null | grep -q '^LEAK' && break
  sleep 2
done
"$here/scripts/check-seat-env.sh" "$run" 1 || { echo "ISOLATION FAILED: stop the run (band rm each seat)" >&2; exit 1; }
