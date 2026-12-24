# Schedules

Setting up recurring runs, how they ship, and what to do when one fails to start.
What a run does is in `routines.md`.

## Durable operation

Monitoring and repair have different lifetimes:

| Layer | Purpose | Dependency |
| --- | --- | --- |
| Agent-independent checks | Alarms, scheduled production smoke and cost alerts | Their cloud or CI service, credentials and delivery path |
| Durable agent schedule | Daily review and bounded health triage | A running host, valid credentials and an approved execution policy |
| Optional session cron | Temporary checks during an active session | Session availability and task expiry |

Use one scheduler per repo and mode. A session cron is an alternative or a
reminder, not a second operator running beside the timer. Manual unattended runs
use the same wrapper and lock. A different host has a different lock: designate
one operator host, or add shared coordination before scheduling on several.
Git worktrees have distinct paths; register only the designated operations
checkout for a logical app. Independent monitoring remains necessary when an
agent is blocked, skipped or offline.

## Linux user timer

Prepare and review units before installing. A requested schedule includes its
necessary setup, but an ordinary health review does not authorize recurring work.

Setup that makes a schedule run without supervision:

1. **Token.** The owner runs `claude setup-token` once per host and saves it:
   `printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' '<token>' > ~/.config/operate-app.env && chmod 600 ~/.config/operate-app.env`.
   A claude.ai login expires, after which the CLI quietly falls back to Console
   (API) billing. The installer refuses to install without the token, and every
   unit loads the file.
2. **Heartbeat.** Create one heartbeat per app in the monitoring service already
   in use (Better Stack: period one day, grace six hours for daily) and pass its
   URL with `--heartbeat-url`. The wrapper pings it on success and pings
   `<url>/fail` on any failure, so the owner hears about a broken run without
   reading logs. Without one, a stopped timer goes unnoticed.
3. **Install and verify.** Run the installer, then start the health service once
   and confirm it wrote an update. Daily runs push branches and open PRs, so
   also check that works without your terminal's agent or keyring:
   `systemd-run --user --wait --pipe -p WorkingDirectory=/absolute/repo sh -c 'git push --dry-run origin HEAD:refs/heads/operate-app-push-check && gh auth status'`.
   If it fails, use an HTTPS remote with gh as the credential helper
   (`gh auth setup-git`) or make the SSH agent socket available to user services.

4. **Shipping authority.** Ask the owner once how scheduled runs ship and
   record the answer in the runbook's Authority table: `pr` (open pull requests
   and wait for the owner), `merge` (also merge its own pull requests once
   checks pass) or `push` (also push verified commits to the default branch).
   Then repeat it to the permission check with `--ship`, or later with
   `approve.sh`. An owner who won't review pull requests daily needs `merge` or
   `push`, or the work never reaches users.

```bash
~/.claude/skills/operate-app/scripts/install-timer.sh /absolute/repo --dry-run
~/.claude/skills/operate-app/scripts/install-timer.sh /absolute/repo --daily 08:15 --health 6 \
  --heartbeat-url https://uptime.betterstack.com/api/v1/heartbeat/<id> --ship merge
~/.claude/skills/operate-app/scripts/approve.sh /absolute/repo --ship merge \
  --approve 'Pushing master to the prod branch, which deploys production'
~/.claude/skills/operate-app/scripts/install-timer.sh /absolute/repo --uninstall --dry-run
~/.claude/skills/operate-app/scripts/install-timer.sh /absolute/repo --uninstall
systemctl --user list-timers 'operate-app-*'
```

Defaults are daily at 09:30 in the host timezone and health every three hours.
Health runs start at minute 17; timers add a small randomized delay. Daily runs
catch up after downtime; health waits for the next scheduled interval.
`--health 0` disables health scheduling. The installer prints exact unit names
and the manual test command. Names include a hash of the canonical repo path so
repositories sharing a basename stay separate.

The wrapper locks the repo's state directory, starts `claude -p` in that checkout,
and limits runtime (daily four hours, health 45 minutes, including any wait for a
usage limit to reset). A run finding the lock held is recorded as skipped, not
queued. Transcript retention is bounded. Inspect both the transcript and
`journalctl --user -u <service>` for failures that occur before logging starts.

The wrapper turns silent failures into failed runs:

| Exit | Meaning | Fix |
| --- | --- | --- |
| 78 | No `CLAUDE_CODE_OAUTH_TOKEN` | `claude setup-token`, update the env file |
| 79 | Sign-in failed or the CLI fell back to Console billing; the run is stopped | Same |
| 80 | The agent exited 0 but wrote no update, so it checked nothing | Read the transcript; usually denied tools |
| 81 | The Claude subscription's usage limit stopped the run; `resets=` in the transcript says until when | See below |
| 124 | Hit the run limit | Narrow the work or raise the limit |

On a usage limit the wrapper waits for the reset, plus 1 to 20 minutes that differ
by repo, and tries once more if at least a quarter of the run limit would be
left; otherwise it exits 81 at once. Every
run and session on a subscription shares the same limits. If 81 keeps coming
back, space the timers out and move them to hours when nobody is working. When
the message names a model, only that model is used up: choose another in Claude
settings.

The wrapper also unsets `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL` and the
Bedrock, Vertex and Foundry switches so the run uses the subscription token. An
`apiKeyHelper` in Claude settings still wins over the token; don't configure one
on an operator host.

The permission default is `auto`: the run can use its tools while the auto-mode
classifier blocks risky actions. `dontAsk` denies every tool not already allowed,
which in practice leaves a scheduled run unable to check anything; use it only
with a complete allowlist. `--permission-mode` sets it at install time. The mode
never grants business authority. Never use bypass-permission flags. Inspect `claude --help`
for the installed CLI before changing invocation options.

## Shipping authority and the permission check

In `auto` mode a classifier reviews each action. It reads the run's prompt, the
`CLAUDE.md` loaded at start and the `autoMode` rules in user settings. It does
not read the runbook. Merging without a human review, and pushing or merging to
a branch that deploys production, are blocked unless the approval is stated
where the classifier can see it, so a run with full authority in its runbook is
still stopped, and not on every day. Two more things make it worse:

- `autoMode` is read from user settings, managed settings and `--settings`,
  never from a repo's `.claude/settings*.json`. An `autoMode.environment` in
  `~/.claude/settings.json` written for one project applies to every repo on
  the host. If it names that project as the only trusted repo, every other
  repo's pushes look like pushes to an outside repository.
- A permission allow rule matches one command. A push or merge chained after
  other commands (`git add … && git commit … && git push …`) is judged as a
  whole. Run the push or merge by itself.

`approve.sh <repo> --ship pr|merge|push` writes
`~/.config/operate-app/<repo-id>.settings.json`, and the wrapper passes it with
`--settings` on every run and names the approvals in the daily prompt. The file
adds this checkout and its remote as trusted source control (keeping the
built-in defaults) and states the approved merge or push in words. It adds no
permission allow rules, so the classifier still reviews every command; it just
knows what the owner approved. Health runs never get the file. Add an
app-specific approval with `--approve 'the action in words'`, for example a
push to a `prod` branch or a deploy command run from the host. Name the target:
the classifier wants the production target spelled out. Earlier `--approve`
entries are kept; `--reset` starts over. Check the result from the checkout
with `claude --settings <file> auto-mode config`.

The file repeats an approval; it does not create one. Write it only from an
owner decision recorded in the runbook, and keep its text no wider than that
row. If a run is still blocked on an approved action, the update says which
command; widen the wording of that approval, not the permission mode.

## Hiding what runs never use

Optional. Every request of a run carries the definitions of all connected tools,
plugins and skills, which can outweigh the work itself. A `trim.json` in
`~/.config/operate-app/` hides the ones listed, for every app's daily and health
runs on this host. The owner's own sessions keep them. It is JSON with any of:

| Key | Value |
| --- | --- |
| `permissions` | an object with only `deny`: a list of tool names or patterns, such as `mcp__<server>__create_*` |
| `enabledPlugins` | plugin id to `false` |
| `skillOverrides` | skill name to `"off"` |
| `deniedMcpServers` | a list of `{"serverName": "<name>"}` |

It can only take access away, and approvals are unaffected. With a mistake or
anything else in the file, the wrapper ignores all of it and says so on the first
line of the transcript, so start one health service by hand after each edit. Before listing a tool, check in the
transcripts that no run used it, and keep what a run needs in an incident.
Compare a run's starting context before and after.

## Service settings

The installer snapshots `PATH` and `XDG_STATE_HOME` into each service and adds
the token env file, permission mode and heartbeat URL. It does not
start a login shell or inherit other variables from the installing terminal.
Configure a specific service with `systemctl --user edit <exact-service-name>`
when an approved non-default policy or runtime limit is needed, for example:

```ini
[Service]
Environment="OPERATE_APP_PERMISSION_MODE=auto"
Environment="OPERATE_APP_DAILY_LIMIT=4h"
Environment="OPERATE_APP_HEALTH_LIMIT=45m"
```

Limits accept positive whole seconds, minutes or hours (`30s`, `45m`, `4h`);
keep them below the service's `TimeoutStartSec`, allowing its 60-second kill grace.
Keep the token in the env file; do not paste secrets into unit files or the
runbook. `systemctl --user edit` reloads units itself; after editing a drop-in
by hand, run `systemctl --user daemon-reload` or the next run ignores it. Arbitrary
`OPERATE_APP_CLAUDE_ARGS` is rejected: use Claude settings for model and tool
configuration. Manual runs load the same env file when the caller has no token set.

Run the emitted health service manually once and inspect the result before
calling the schedule active. With `--health 0`, use
`scripts/run.sh /absolute/repo health` for a manual read-only check; verify the
daily service environment separately within its authorized scope. Confirm systemd user services are supported and
whether lingering is enabled; timers cannot run on a powered-off host. Record
host timezone, credential expiry, the exact units, last successful execution and
who notices missed runs. Monitoring for stale agent runs must live outside the
agent itself. Keep paths to credentials, not their values, in the runbook.

Do not create credentials, enable lingering, or change shared permissions merely
to resolve a missing capability. Carry forward existing authorization, prepare
any remaining decision, and continue independent work.

## Between runs

`scripts/watch.py <config.json>` asks each app's pages (`checks.txt`) without a model
and starts `run.sh <repo> incident` when one fails three times over 90 seconds. Put it on
a 15-minute timer. It limits itself to one run per app in six hours and three a day, and
does nothing when this host has no connection. An incident run may only do what
`~/.config/operate-app/<repo-id>.incident.json` states. Write that file from an owner's
decision, normally just rolling back a recent release of this operation. Before relying
on it, start one incident run by hand with a text that says it is a drill.

## Less often than daily

An app that changes little can run every other day. Keep the daily timer and let
the service skip days, in a drop-in for `<service>.d/`. The remainder, 0 or 1,
picks which days (counted in UTC):

```ini
[Service]
ExecCondition=/bin/sh -c '[ $(( $(date +%%s) / 86400 %% 2 )) -eq 0 ]'
```

`OnCalendar=*-*-1/2` would run on the 31st and again on the 1st. A skipped day
sends no heartbeat, so set the heartbeat's period to two days in the same change.
To stop an app's runs, disable the timer and pause its heartbeat, and leave its
alarms and uptime checks on.

## Other schedulers

Use an already established scheduler when it has the required repo, tools and
credentials. Do not install systemd as a dependency on an unsupported platform.
For session crons, discover available tools, inspect task expiry and renew only
those this operation owns. Session tasks are not a durable substitute: see the
[current scheduling documentation](https://code.claude.com/docs/en/scheduled-tasks).
Do not assume local AWS profiles or local connectors exist in a cloud runner.
