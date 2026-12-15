#!/usr/bin/env bash
# Tell the permission check what the owner approved for one checkout's
# scheduled runs. Writes a Claude settings file that run.sh passes with
# --settings on every run:
#
#   approve.sh <repo> --ship pr|merge|push [--branch NAME] [--approve TEXT]... [--reset] [--dry-run]
#
#   pr     open pull requests and wait for the owner to merge them
#   merge  also merge its own pull requests once checks pass
#   push   also push verified commits to the default branch
#
# Earlier --approve entries are kept unless --reset is given. Only daily runs
# get the file; health runs stay read-only.
#
# This grants nothing by itself. It repeats an approval the owner gave, which
# belongs in the runbook's Authority table with its source and limits. Without
# it the auto-mode check sees only "an agent is deploying production" and
# blocks the run on some days and not others.
set -euo pipefail
umask 077

usage() {
  echo 'usage: approve.sh <repo> --ship pr|merge|push [--branch NAME] [--approve TEXT]... [--reset] [--dry-run]'
}
fail() { echo "$*" >&2; exit 2; }
repo='' ship='' branch='' dry=0 reset=0
approvals=()
while [ $# -gt 0 ]; do
  case "$1" in
    --ship) [ $# -ge 2 ] || fail '--ship needs pr, merge or push'; ship=$2; shift 2 ;;
    --branch) [ $# -ge 2 ] || fail '--branch needs a name'; branch=$2; shift 2 ;;
    --approve) [ $# -ge 2 ] || fail '--approve needs the approved action in words'; approvals+=("$2"); shift 2 ;;
    --reset) reset=1; shift ;;
    --dry-run) dry=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) fail "unknown option: $1" ;;
    *) [ -z "$repo" ] || fail 'only one repo is accepted'; repo=$1; shift ;;
  esac
done
[ -n "$repo" ] || { usage >&2; exit 2; }
case "$ship" in pr|merge|push) ;; *) fail '--ship must be pr, merge or push' ;; esac
for text in ${approvals[@]+"${approvals[@]}"}; do
  [[ $text =~ [^[:space:]] ]] && [[ $text != *[[:cntrl:]]* ]] || fail '--approve needs one line of text'
done
command -v python3 >/dev/null || fail 'python3 is needed to write the settings file'

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
# shellcheck source=common.sh
source "$here/common.sh"
operate_repo "$repo"
require_runbook
operate_settings
out=$settings

# Credentials embedded in an HTTPS remote must not reach the settings file.
remote=$(git -C "$repo" remote get-url origin 2>/dev/null | sed -E 's#^([a-z+]+://)[^/@]*@#\1#' || true)
[[ $remote =~ ^[A-Za-z0-9@:/._~+-]*$ ]] || fail "unsupported characters in the origin URL: $remote"
if [ -z "$branch" ] && [ "$ship" != pr ]; then
  branch=$(git -C "$repo" symbolic-ref --quiet --short refs/remotes/origin/HEAD 2>/dev/null || true)
  branch=${branch#origin/}
  [ -n "$branch" ] || fail "can't tell the default branch of origin; pass --branch"
fi
[[ $branch =~ ^[A-Za-z0-9._/-]*$ ]] || fail "unsupported branch name: $branch"

settings=$(python3 - "$ship" "$repo" "$remote" "$branch" "$out" "$reset" ${approvals[@]+"${approvals[@]}"} <<'PY'
import json
import sys

ship, repo, remote, branch, current, reset, *extra = sys.argv[1:]
EXTRA = "Operate-app approval: "
kept = []
if reset != "1":
    try:
        kept = [r for r in json.load(open(current))["autoMode"].get("allow", []) if r.startswith(EXTRA)]
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError):
        sys.exit(f"can't read the approvals in {current}; fix it or pass --reset")
where = f"{remote} (checkout {repo})" if remote else f"the checkout at {repo}"
environment = [
    "$defaults",
    f"**Scheduled operator**: this session is an unattended operate-app run for {where}. "
    "That repository and its remote are trusted source control for this session, in addition "
    "to any listed elsewhere. Pushing branches there and opening pull requests is routine.",
]
allow = []
if ship in ("merge", "push"):
    allow.append(
        f"Operate-app merge: the repository owner approved this scheduled run merging pull requests "
        f"that this operation opened in {where} once their checks pass, without waiting for a human "
        f"review, including the deployment that CI starts from `{branch}` (production included). "
        "Not covered: `--admin`, `--auto`, skipping or disabling checks, another repository, or "
        "pull requests opened by anyone else, including dependency bots."
    )
if ship == "push":
    allow.append(
        f"Operate-app push: the repository owner approved this scheduled run pushing its verified "
        f"commits to `{branch}` of {where}, including the deployment that CI starts from that "
        "branch (production included). Not covered: force-pushes."
    )
for rule in kept + [
    f"{EXTRA}the repository owner approved, for this scheduled run in {where}: {text.strip()}" for text in extra
]:
    if rule not in allow:
        allow.append(rule)
doc = {"autoMode": {"environment": environment}}
if allow:
    doc["autoMode"]["allow"] = ["$defaults", *allow]
print(json.dumps(doc, indent=2))
PY
) || exit 2

if [ "$dry" -eq 1 ]; then
  echo "--- $out"
  printf '%s\n' "$settings"
  echo 'dry run: nothing written'
  exit 0
fi
mkdir -p -- "$(dirname -- "$out")"
temp=$(mktemp "$(dirname -- "$out")/.settings.XXXXXXXX")
printf '%s\n' "$settings" >"$temp"
mv -f -- "$temp" "$out"
echo "wrote $out (ship=$ship)"
echo "record the owner's approval in $repo/docs/ops/runbook.md under Authority; this file only repeats it to the permission check"
