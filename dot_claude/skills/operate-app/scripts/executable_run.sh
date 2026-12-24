#!/usr/bin/env bash
# One unattended operate-app pass: run.sh <repo path> <daily|health|incident>.
# An incident run is started by watch.py, with what it saw in OPERATE_APP_INCIDENT.
#
# Exit codes: the agent's own code, 124 on timeout, and these wrapper checks:
#   78  no CLAUDE_CODE_OAUTH_TOKEN (run `claude setup-token`)
#   79  the CLI fell back to Console/API billing or failed to authenticate
#   80  the agent exited 0 but wrote no update, so nothing was checked
#   81  the subscription's usage limit stopped the run. The log has the reset
#       time. The run waits and tries once more if the reset leaves at least a
#       quarter of the run limit.
# Owner approvals written by approve.sh (<config>/operate-app/<repo-id>.settings.json)
# are passed to the CLI with --settings and named in the daily prompt. A
# trim.json in the same folder hides tools, plugins and skills from both modes.
# Any non-zero exit pings "$OPERATE_APP_HEARTBEAT_URL/fail" when one is set.
set -euo pipefail
umask 077

usage() { echo 'usage: run.sh <repo path> <daily|health|incident>' >&2; exit 2; }
[ $# -eq 2 ] || usage
mode=$2
case "$mode" in daily|health|incident) ;; *) usage ;; esac
[ "$mode" != incident ] || [ -n "${OPERATE_APP_INCIDENT:-}" ] || { echo 'an incident run needs OPERATE_APP_INCIDENT' >&2; exit 2; }
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
operate_repo "$1"
require_runbook

# Credentials come from one private env file so timers and manual runs match.
env_file=${OPERATE_APP_ENV_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/operate-app.env}
if [ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] && [ -r "$env_file" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$env_file"
  set +a
fi
# A scheduled run must use the subscription token, not API credits or another
# provider. (An apiKeyHelper in Claude settings still takes precedence.)
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN ANTHROPIC_BASE_URL \
  CLAUDE_CODE_USE_BEDROCK CLAUDE_CODE_USE_VERTEX CLAUDE_CODE_USE_FOUNDRY

permission=${OPERATE_APP_PERMISSION_MODE:-auto}
case "$permission" in dontAsk|auto|acceptEdits|manual|plan) ;; *) echo "unsupported permission mode: $permission" >&2; exit 2 ;; esac
if [ -n "${OPERATE_APP_CLAUDE_ARGS:-}" ]; then
  echo 'OPERATE_APP_CLAUDE_ARGS is unsupported; use Claude settings for model and tool configuration' >&2
  exit 2
fi
case "$mode" in
  daily) limit=${OPERATE_APP_DAILY_LIMIT:-4h} ;;
  incident) limit=${OPERATE_APP_INCIDENT_LIMIT:-45m} ;;
  *) limit=${OPERATE_APP_HEALTH_LIMIT:-45m} ;;
esac
[[ $limit =~ ^[1-9][0-9]*(s|m|h)$ ]] || { echo 'run limit must be a positive integer followed by s, m or h' >&2; exit 2; }
# What the owner approved for this checkout's runs, for the permission check.
# Health runs are read-only and never get it. Incident runs get a file of their
# own, <repo-id>.incident.json, which should hold the rollback approval only.
operate_settings
[ "$mode" != incident ] || settings=${settings%.settings.json}.incident.json
trim=$(dirname -- "$settings")/trim.json
claude_args=()
approved=''
if [ "$mode" = health ]; then
  settings=none
elif [ -f "$settings" ]; then
  approved=$(python3 - "$settings" <<'PY'
import json
import sys

rules = json.load(open(sys.argv[1])).get("autoMode", {}).get("allow", [])
print(" ".join(r for r in rules if r != "$defaults"))
PY
  ) || { echo "unreadable settings file: $settings (rewrite it with approve.sh)" >&2; exit 2; }
  claude_args+=(--settings "$settings")
else
  settings=none
fi
if [ -f "$trim" ]; then
  base=$settings
  [ "$base" != none ] || base=-
  # It only saves tokens, so a mistake in it must not cost a night: run without it.
  if merged=$(python3 "$here/trim_settings.py" "$base" "$trim"); then
    claude_args=(--settings "$merged")
  else
    echo "run.sh: ignoring $trim" >&2
    trim="ignored($trim)"
  fi
else
  trim=none
fi
heartbeat=${OPERATE_APP_HEARTBEAT_URL:-}
[ -z "$heartbeat" ] || [[ $heartbeat = https://* ]] || { echo 'OPERATE_APP_HEARTBEAT_URL must be https' >&2; exit 2; }

ping_heartbeat() { # exit status
  [ -n "$heartbeat" ] || return 0
  local url=${heartbeat%/}
  [ "$1" -eq 0 ] || url+=/fail
  curl -fsS -m 10 --retry 3 -o /dev/null "$url" || echo 'run.sh: heartbeat ping failed' >&2
}

state=${XDG_STATE_HOME:-$HOME/.local/state}/operate-app/$repo_id
[[ $state = /* ]] || { echo 'XDG_STATE_HOME must be absolute' >&2; exit 2; }
mkdir -p -- "$state/runs" "$state/updates"
chmod 700 -- "$state" "$state/runs" "$state/updates"
# Both modes share the same lock. Overlapping runs are skipped, never queued.
exec 9>"$state/lock"
if ! flock -n 9; then
  echo "$(date -u +%FT%TZ) $mode skipped: another operate-app run holds the lock" >>"$state/runs/skipped.log"
  exit 0
fi
log=$(mktemp "$state/runs/$(date -u +%Y-%m-%dT%H%M%SZ)-$mode-XXXXXXXX.log")
fail_early() { # status message
  echo "run.sh: $2" | tee -a "$log" >&2
  ping_heartbeat "$1"
  exit "$1"
}
command -v claude >/dev/null || fail_early 127 'claude is not on PATH'
[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || fail_early 78 "no CLAUDE_CODE_OAUTH_TOKEN. Run \`claude setup-token\` and put CLAUDE_CODE_OAUTH_TOKEN=<token> in $env_file (mode 600)."

prompt="Scheduled operate-app $mode run. You are this app's autonomous operator: the owner is busy and not watching, so keep the app healthy and improving without waiting on them. Load the operate-app skill and docs/ops/runbook.md for this checkout and follow its runbook. Honor recorded authorizations and repository instructions; do not bootstrap, install schedules, broaden tool access or bypass approvals. If a permission or credential is missing, record it once and continue every independent check. Before finishing, write a new or updated update file under $state/updates/; a run that writes none is treated as failed. Send reports only to an explicitly authorized destination."
if [ "$mode" = daily ]; then
  prompt+=" Follow the daily procedure and the skill's Autonomy section, including the weekly pass when due. Unless an incident takes the whole run, ship at least one evidence-backed improvement as a pull request from an isolated worktree (a fix, SEO, UX with screenshots, conversion, performance, tests or doc drift). Merge and deploy your own finished work where the runbook records that authority for scheduled runs, in this run; otherwise leave the pull request open."
  [ -z "$approved" ] || prompt+=" The owner has approved the following for this scheduled run, within the runbook's limits. $approved"
elif [ "$mode" = incident ]; then
  prompt+=" This is an incident run: a check outside Claude found the app down. $OPERATE_APP_INCIDENT First see whether it is still down; if it is fine, write that with the times and stop. If somebody is releasing right now, wait for that release and its own checks. Then find the cause, starting with what was released just before the first failure. Follow the incident steps in the skill and the runbook. Change nothing in production except the rollback described below, if one is: no new release, data, settings, DNS or permission change. Work from the default branch in a temporary worktree, because this checkout can be behind. When a rollback is not approved or would not help, write the exact fix and who has to make it. Leave an update with the times, the evidence, what you did and how the site answers now."
  [ -z "$approved" ] || prompt+=" The owner has approved the following for this run. $approved"
else
  prompt+=" Follow the bounded health procedure: URLs, alarms, error aggregates since the last completed check and scheduled smoke. Keep production access read-only: do not fix, merge, deploy or perform containment mutations. Record incidents for the next daily run. Stay quiet unless an authorized urgent notification is needed."
fi

# Match the CLI's own message lines, not words an agent's report might use.
# billing: the CLI fell back from the expired login to Console (API) billing.
# auth: no usable credential at all; the run cannot have done anything.
billing_line='^Warning: .*usage is billed to .*\(Claude Console\)'
auth_line='^(Failed to authenticate|Invalid API key|API Error: 401)'
billing_problem() { grep -qE "$billing_line" "$log"; }
auth_problem() { grep -qE "$auth_line" "$log"; }

# "You've hit your 5-hour limit · resets 2:10am (America/Los_Angeles) · ..."
# "You've hit your <model> limit · resets Dec 23, 10am (America/Los_Angeles). ..."
limit_line="^You('|’)ve hit your .*limit"
usage_limit() { # prints the last such line this attempt wrote
  tail -c "+$((attempt_start + 1))" "$log" | grep -E "$limit_line" | tail -n 1 | grep .
}
reset_epoch() { # limit-line now; prints the reset time, or fails if it can't be read
  local re='resets (([A-Z][a-z]{2} [0-9]{1,2}), )?([0-9]{1,2}(:[0-9]{2})?[ap]m) \(([A-Za-z0-9_+/-]+)\)' day clock zone at
  [[ $1 =~ $re ]] || return 1
  day=${BASH_REMATCH[2]} clock=${BASH_REMATCH[3]} zone=${BASH_REMATCH[5]}
  # date silently reads an unknown zone as UTC.
  [ -f "/usr/share/zoneinfo/$zone" ] || return 1
  at=$(TZ=$zone date -d "$day $clock" +%s 2>/dev/null) || return 1
  # A time that has passed means tomorrow, or next year for a date, unless it
  # only just passed.
  if [ "$at" -lt $(($2 - 600)) ]; then
    at=$(TZ=$zone date -d "${day:-tomorrow} $clock${day:+ next year}" +%s) || return 1
  fi
  echo "$at"
}

run_agent() { # prompt seconds; sets status
  attempt_start=$(stat -c %s "$log")
  status=0
  timeout --signal=TERM --kill-after=60s "$2" \
    claude -p "$1" ${claude_args[@]+"${claude_args[@]}"} --permission-mode "$permission" --permission-prompts none </dev/null >>"$log" 2>&1 &
  local agent=$!
  while kill -0 "$agent" 2>/dev/null; do
    if billing_problem; then kill -TERM "$agent" 2>/dev/null || true; break; fi
    sleep 1
  done
  wait "$agent" || status=$?
}

case "$limit" in *h) limit_s=$((${limit%h} * 3600)) ;; *m) limit_s=$((${limit%m} * 60)) ;; *) limit_s=${limit%s} ;; esac
marker=$(mktemp "$state/runs/.start-XXXXXXXX")
cd -- "$repo"
deadline=$(($(date +%s) + limit_s))
echo "== operate-app $mode repo=$repo start=$(date -u +%FT%TZ) limit=$limit permission=$permission settings=$settings trim=$trim" >>"$log"
run_agent "$prompt" "$limit_s"
limited=''
# Runs stopped by the same limit would all start again at the reset, so each repo
# waits its own 1 to 20 minutes more.
after_reset=$((60 * (1 + $(printf %s "$repo_id" | cksum | cut -d' ' -f1) % 20)))
for attempt in 1 2; do
  # 124 is the run limit; a sign-in problem is reported as such below.
  if [ "$status" -eq 0 ] || [ "$status" -eq 124 ] || billing_problem || ! limited=$(usage_limit); then
    limited=''
    break
  fi
  now=$(date +%s)
  if reset=$(reset_epoch "$limited" "$now"); then
    resets=$(date -u -d "@$reset" +%FT%TZ)
  else
    reset='' resets=unknown
  fi
  if [ "$attempt" -eq 2 ] || [ -z "$reset" ] || [ $((reset + after_reset + limit_s / 4)) -gt "$deadline" ]; then
    echo "== run.sh: Claude usage limit reached; resets=$resets; not retrying" >>"$log"
    break
  fi
  pause=$((reset + after_reset - now))
  [ "$pause" -gt 0 ] || pause=60
  echo "== run.sh: Claude usage limit reached; resets=$resets; trying once more in ${pause}s" >>"$log"
  sleep "$pause"
  touch -- "$marker" # an update the first attempt left behind doesn't count for the second
  run_agent "$prompt An earlier attempt at this run was cut off by the usage limit. Check what it finished (open pull requests, deployed revision, state and any unfinished update) and continue from there." "$((deadline - $(date +%s)))"
done
if billing_problem || { [ "$status" -ne 0 ] && auth_problem; }; then
  echo "== run.sh: sign-in or billing problem; stopped. Refresh with \`claude setup-token\` and $env_file" >>"$log"
  status=79
elif [ -n "$limited" ]; then
  status=81
elif [ "$status" -eq 0 ] && [ -z "$(find "$state/updates" -type f -newer "$marker" -print -quit)" ]; then
  echo "== run.sh: agent exited 0 but wrote nothing to $state/updates; treating the run as failed" >>"$log"
  status=80
fi
rm -f -- "$marker"
echo "== end=$(date -u +%FT%TZ) exit=$status" >>"$log"
ping_heartbeat "$status"

# Sort NUL-delimited names so an unusual XDG path cannot change what is deleted.
mapfile -d '' -t logs < <(find "$state/runs" -maxdepth 1 -name '*.log' ! -name skipped.log -printf '%T@ %f\0' | sort -zrn)
for ((i = 200; i < ${#logs[@]}; i++)); do
  rm -f -- "$state/runs/${logs[i]#* }"
done
exit "$status"
