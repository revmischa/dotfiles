#!/bin/bash
# Register the forest-worktree WorktreeCreate hook in Claude Code's settings.json.
#
# settings.json is deliberately NOT managed by chezmoi (it holds machine-local
# state and UI preferences). This script only merges in the single hook entry
# that points `claude --worktree` at ~/.forest via forest-worktree.sh, creating
# the file if it doesn't exist. It is idempotent: a no-op once the hook is there.
set -euo pipefail

settings="$HOME/.claude/settings.json"
cmd="bash '$HOME/.claude/hooks/forest-worktree.sh'"

command -v jq >/dev/null 2>&1 || { echo "jq not found; skipping Claude worktree hook setup" >&2; exit 0; }

mkdir -p "$(dirname "$settings")"
[ -f "$settings" ] || echo '{}' >"$settings"

entry=$(jq -n --arg cmd "$cmd" \
    '{hooks: [{type: "command", command: $cmd, timeout: 30}]}')

tmp=$(mktemp)
jq --arg cmd "$cmd" --argjson entry "$entry" '
  .hooks //= {}
  | .hooks.WorktreeCreate //= []
  | if any(.hooks.WorktreeCreate[]?.hooks[]?; .command == $cmd)
    then .
    else .hooks.WorktreeCreate += [$entry]
    end
' "$settings" >"$tmp" && mv "$tmp" "$settings"
