#!/bin/sh
# Remembers which Claude session runs in which herdr-core (hc) terminal, so a
# terminal that herdr-core recovers after a restart can resume it. See the
# hc-claude block in ~/.zshrc for the resume side.
#
# SessionStart (startup/resume/clear/compact) records the session id.
# SessionEnd removes it only when you quit Claude yourself (/exit, Ctrl-D,
# logout); a kill at shutdown keeps it so the session comes back.
[ -n "${HC_TERMINAL_ID:-}" ] || exit 0
command -v python3 >/dev/null 2>&1 || exit 0
HC_CLAUDE_HOOK_INPUT=$(cat) || exit 0
export HC_CLAUDE_HOOK_INPUT
exec python3 -I - <<'PY'
import json, os, sys
try:
    data = json.loads(os.environ["HC_CLAUDE_HOOK_INPUT"])
except Exception:
    sys.exit(0)
tid = os.environ["HC_TERMINAL_ID"]
core = os.path.basename(os.environ.get("HC_TERMINAL_SOCKET", "default.sock")).removesuffix(".sock")
state = os.path.join(os.environ.get("XDG_STATE_HOME", os.path.expanduser("~/.local/state")), "hc-claude", core)
path = os.path.join(state, tid + ".json")
event = data.get("hook_event_name")
sid = data.get("session_id")
if event == "SessionStart" and sid and not data.get("agent_id"):
    os.makedirs(state, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump({"session_id": sid, "cwd": data.get("cwd") or os.getcwd()}, f)
    os.replace(tmp, path)
elif event == "SessionEnd" and data.get("reason") in ("prompt_input_exit", "logout"):
    try:
        with open(path) as f:
            if json.load(f).get("session_id") == sid:
                os.remove(path)
    except (OSError, ValueError):
        pass
PY
