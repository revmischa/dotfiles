#!/usr/bin/env bash
# What is live, is it healthy, what changed since the last good daily run.
#
#   morning.sh <repo path>
#
# Read-only apart from `git fetch`. Prints a report and exits 0; look in it for
# "FAIL" (a check found a problem) and "unknown" (a check couldn't run, which
# says nothing about the app). "none" means the check ran and found nothing.
#
# Health checks come from docs/ops/checks.txt in the repo and checks.txt in the
# app's state directory. Either may be missing. One check a line:
#   url 200 https://www.example.com/        expected status, redirects not followed
#   live https://www.example.com/health     status and the first 200 characters
#   aws my-profile us-east-1                alarms now, and changes since the last run
set -uo pipefail

[ $# -eq 1 ] || { echo 'usage: morning.sh <repo path>' >&2; exit 2; }
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
operate_repo "$1" || exit 2
state=${XDG_STATE_HOME:-$HOME/.local/state}/operate-app/$repo_id
cd -- "$repo" || exit 2
# Nothing here may write to the checkout or wait for an answer.
export GIT_OPTIONAL_LOCKS=0 GIT_TERMINAL_PROMPT=0 GH_PROMPT_DISABLED=1 AWS_PAGER=''

say() { printf '\n## %s\n' "$1"; }
cap() { # lines [width]; also drops control characters, since titles and pages are other people's text
  LC_ALL=C tr -d '\000-\010\013-\037\177' | cut -c1-"${2:-220}" |
    awk -v n="$1" 'NR <= n; END { if (NR > n) print "... " NR - n " more lines" }'
}
# Runs a command with a time limit and leaves its output in $out. If it fails,
# prints "unknown" with the reason instead, so a broken check can't look healthy.
try() { # seconds command...
  local limit=$1 rc=0 why
  shift
  command -v "$1" >/dev/null || { echo "unknown: $1 is not installed"; return 1; }
  out=$(timeout "$limit" "$@" 2>&1 </dev/null) || rc=$?
  [ "$rc" -ne 0 ] || return 0
  why=$(grep -v '^[[:space:]]*$' <<<"$out" | tail -n 1 | cap 1)
  [ "$rc" -ne 124 ] || why="no answer in ${limit}s"
  echo "unknown: $1 failed ($rc): ${why:-no message}"
  return 1
}
show() { cap "$@" <<<"${out:-none}"; }

# The last daily run that finished well; everything below looks back to it.
since='' failed=''
while IFS= read -r log; do
  end=$(grep -E '^== end=' "$log" | tail -n 1 | sed 's/.*exit=//')
  if [ "$end" = 0 ]; then
    since=$(grep -oE -m1 '^== operate-app daily .*start=[0-9TZ:-]+' "$log" | sed 's/.*start=//')
    [ -z "$since" ] || break
  fi
  if [ -n "$end" ]; then end="exit=$end"; else end='did not finish (this run, or one that was stopped)'; fi
  failed+="$(basename -- "$log" | cut -c1-18) $end"$'\n'
done < <(find "$state/runs" -maxdepth 1 -name '*-daily-*.log' 2>/dev/null | sort -r)
say 'Daily runs'
if [ -n "$since" ]; then
  echo "last good one started $since; now $(date -u +%FT%TZ)"
else
  since=$(date -u -d '7 days ago' +%FT%TZ)
  echo "unknown: no good daily run on record; looking back 7 days, to $since"
fi
[ -z "$failed" ] || { echo 'since then:'; printf '%s' "$failed" | cap 6; }

say 'Repository'
try 60 git -c gc.auto=0 -c maintenance.auto=false fetch -q --no-write-fetch-head origin ||
  echo 'what follows is as of the last fetch'
main=$(git symbolic-ref -q --short refs/remotes/origin/HEAD) || main=origin/main
if try 20 git status --porcelain; then
  echo "checkout: $(git rev-parse --short HEAD 2>/dev/null || echo 'no commits'), $(grep -c . <<<"$out") uncommitted files"
fi
if try 20 git rev-parse --verify --short "$main^{commit}"; then
  echo "$main: $out"
  echo "commits on $main since then:"
  try 20 git log --since="$since" --format='%h %an: %s' "$main" && show 15 140
  echo 'of those, changed the runbook:'
  try 20 git log --since="$since" --format='%h %s' "$main" -- docs/ops/runbook.md && show 5 140
fi
echo 'open pull requests:'
# shellcheck disable=SC2016 # $c is jq's
try 40 gh pr list --limit 50 --json number,title,author,isDraft,mergeable,statusCheckRollup --jq '
  .[] | [.statusCheckRollup[]? | (.conclusion // "") as $c | (if $c != "" then $c else (.state // .status // "?") end)] as $c
  | "#\(.number) \(.author.login) \(if .isDraft then "draft " else "" end)\(.mergeable) checks: \($c | map(select(IN("SUCCESS", "NEUTRAL", "SKIPPED"))) | length) ok, \($c | map(select(IN("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "STARTUP_FAILURE", "ACTION_REQUIRED", "STALE"))) | length) failing, \($c | length) in all: \(.title)"' &&
  show 12 180
echo "CI on ${main#origin/}, newest first:"
try 40 gh run list --branch "${main#origin/}" --limit 5 --json workflowName,status,conclusion,headSha,createdAt --jq \
  '.[] | "\(.createdAt) \(.headSha[:7]) \(.workflowName): \(.status) \(.conclusion)"' && show 5

say 'Unfinished work in worktrees under the state directory'
if try 20 git worktree list --porcelain; then
  trees=$(sed -n 's/^worktree //p' <<<"$out" | grep -F -- "$(realpath -m -- "$state")/")
  while IFS= read -r tree; do
    [ -n "$tree" ] || { echo none; continue; }
    if dirty=$(git -C "$tree" status --porcelain 2>/dev/null) &&
      ahead=$(git -C "$tree" rev-list --count HEAD --not --remotes 2>/dev/null); then
      echo "$(basename -- "$tree") ($(git -C "$tree" branch --show-current)): $(grep -c . <<<"$dirty") uncommitted files, $ahead unpushed commits"
    else
      echo "unknown: can't read $tree"
    fi
  done <<<"$trees" | cap 10
fi

say 'Health'
check_url() { # want url; an empty want also prints the start of the body
  local want=$1 url=$2 got rc=0 body='' code
  command -v curl >/dev/null || { echo "unknown: curl is not installed; $url not checked"; return; }
  got=$(curl -sS --proto '=http,https' --max-time 20 -w '\n%{http_code} %{time_total}s' --url "$url" 2>&1 </dev/null | tr -d '\000') || rc=$?
  code=${got##*$'\n'}
  body=$(LC_ALL=C tr -s '[:cntrl:]' ' ' <<<"${got%$'\n'*}" | head -c 200)
  case "$rc" in
    0) ;;
    1 | 2 | 3 | 4) echo "unknown: curl can't check $url: $(grep -m1 '^curl:' <<<"$got")"; return ;;
    *) echo "FAIL no good answer from $url: $(grep -m1 '^curl:' <<<"$got")"; return ;;
  esac
  if [[ ! $code =~ ^[0-9]{3}\  ]]; then echo "unknown: no status from curl for $url"
  elif [ -n "$want" ] && [ "${code%% *}" = "$want" ]; then echo "ok   $code $url"
  elif [ -n "$want" ]; then echo "FAIL $code (want $want) $url"
  elif [[ $code = 2* ]]; then echo "live $code $url: $body"
  else echo "FAIL $code $url: $body"; fi
}
check_aws() { # profile region
  echo "alarms ($1 $2):"
  if try 40 aws --profile "$1" --region "$2" cloudwatch describe-alarms --alarm-types MetricAlarm CompositeAlarm \
    --query '[MetricAlarms, CompositeAlarms][].[StateValue, AlarmName]' --output text; then
    if grep -qE '^(OK|ALARM|INSUFFICIENT_DATA)[[:space:]]' <<<"$out"; then
      echo "$(grep -c . <<<"$out") alarms; not OK now:"
      out=$(grep -vE '^OK[[:space:]]' <<<"$out"); show 10
    else
      echo 'unknown: no alarms found; wrong account or region, or none were ever made'
    fi
  fi
  echo 'alarm changes since then:'
  try 40 aws --profile "$1" --region "$2" cloudwatch describe-alarm-history --alarm-types MetricAlarm CompositeAlarm \
    --history-item-type StateUpdate --start-date "$since" --output text --query \
    "AlarmHistoryItems[?!contains(HistorySummary, 'from INSUFFICIENT_DATA to OK')].[Timestamp, AlarmName, HistorySummary]" && show 12
}
files=0 urls=0 clouds=0
for checks in docs/ops/checks.txt "$state/checks.txt"; do
  [ -e "$checks" ] || continue
  files=$((files + 1))
  [ -r "$checks" ] || { echo "unknown: can't read $checks"; continue; }
  while read -r kind a b extra || [ -n "$kind" ]; do
    case "$kind:${a:+1}${b:+1}${extra:+1}" in
      '#'* | :) ;;
      url:11) urls=$((urls + 1)); check_url "$a" "$b" ;;
      live:1) urls=$((urls + 1)); check_url '' "$a" ;;
      aws:11) clouds=$((clouds + 1)); check_aws "$a" "$b" ;;
      *) echo "unknown: can't read this line of $checks: $kind $a $b $extra" ;;
    esac
  done < <(tr -d '\r' <"$checks")
done
if [ "$files" -eq 0 ]; then
  echo 'unknown: no checks.txt; check health from the runbook, then add docs/ops/checks.txt'
else
  [ "$urls" -gt 0 ] || echo 'unknown: checks.txt has no url or live line, so no address was checked'
  [ "$clouds" -gt 0 ] || echo 'alarms: not checked here, because checks.txt has no aws line'
fi

say 'Open owner decisions'
if [ ! -f "$state/state.json" ]; then
  echo "unknown: no state.json in $state"
elif try 10 jq -r '
  if has("owner_decisions") then .owner_decisions[] | if type == "object" then "\(.raised // "?") \(.ask // .id)" else tostring end
  else "unknown: no owner_decisions list; keys that may hold it: \([keys[] | select(test("decision|owner"))] | join(", "))" end' "$state/state.json"; then
  show 12
fi

last=$(find "$state/updates" -maxdepth 1 -name '*.md' -printf '%T@ %p\n' 2>/dev/null | sort -rn | head -n 1 | cut -d' ' -f2-)
say "Last update: ${last:-none}"
if [ -n "$last" ]; then
  head -c 2600 -- "$last"
  [ "$(stat -c %s -- "$last")" -le 2600 ] || printf '\n... cut here; read the file for the rest\n'
fi
exit 0
