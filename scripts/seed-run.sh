#!/usr/bin/env bash
# Lay out a fresh workspace for one factory run, outside your home folder.
#
#   scripts/seed-run.sh <run-name> [workspace-root]
#
# Creates <root>/bb-<run>/ with:
#   starfield-buildathon-2026/   the event's kickoff kit, at the pinned commit
#   band-work/result/            a new git repository holding only the factory:
#                                mandates/, factory/ (the bb tool), FACTORY.md
#   band-work/checks/            where harness runs write their reports
#   heavy.lock                   the lock every heavy run shares
#
# The default root is /Users/Shared, so no CLAUDE.md or AGENTS.md in your home folder
# sits above the workspace. It makes no commit in any stage folder: those are the band's.
set -euo pipefail

KIT_URL="https://github.com/band-ai/starfield-buildathon-2026.git"
KIT_COMMIT="4c874963df9ac43f06327dd9367e254a2c697dd1"
here="$(cd "$(dirname "$0")/.." && pwd)"

[[ $# -ge 1 && $# -le 2 && "$1" =~ ^[a-z0-9][a-z0-9-]{0,30}$ ]] || {
  echo "usage: $0 <run-name> [workspace-root]" >&2
  exit 2
}
run="$1"
root="${2:-/Users/Shared}"
workspace="$root/bb-$run"

if [[ -e "$workspace" ]]; then
  echo "$workspace already exists. A run starts from a fresh workspace: pick a new name." >&2
  exit 1
fi

mkdir -p "$workspace/band-work/checks"
git clone --quiet "$KIT_URL" "$workspace/starfield-buildathon-2026"
git -C "$workspace/starfield-buildathon-2026" -c advice.detachedHead=false checkout --quiet "$KIT_COMMIT"

result="$workspace/band-work/result"
git init --quiet -b main "$result"
mkdir -p "$result/factory"
cp -R "$here/mandates" "$result/mandates"
cp -R "$here/src" "$result/factory/src"
find "$result/factory" -name __pycache__ -type d -prune -exec rm -rf {} +
cp "$here/FACTORY.md" "$result/FACTORY.md"
cat > "$result/factory/bb" <<'BB'
#!/usr/bin/env bash
# The factory's measurement tool, runnable with any Python 3.12+ and no install.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
PYTHONPATH="$here/src${PYTHONPATH:+:$PYTHONPATH}" exec python3.12 -m baseline_breaker "$@"
BB
chmod +x "$result/factory/bb"
touch "$workspace/heavy.lock"

git -C "$result" add mandates factory FACTORY.md
git -C "$result" -c user.name="$(git config user.name)" -c user.email="$(git config user.email)" \
  commit --quiet -m "Factory: mandates, measurement tool, FACTORY.md (before the run)"

cat <<NEXT
Workspace ready: $workspace
  kickoff kit   $workspace/starfield-buildathon-2026 (commit ${KIT_COMMIT:0:7})
  result repo   $result
  lock file     $workspace/heavy.lock
  bb            $result/factory/bb

Check it before starting Band:
  uv run bb isolation --claude-home ~/.claude-bb-$run --codex-home ~/.codex-bb-$run --workspace $workspace
NEXT
