# Routines and schedules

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

### Linux user timer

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

### Shipping authority and the permission check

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

### Other schedulers

Use an already established scheduler when it has the required repo, tools and
credentials. Do not install systemd as a dependency on an unsupported platform.
For session crons, discover available tools, inspect task expiry and renew only
those this operation owns. Session tasks are not a durable substitute: see the
[current scheduling documentation](https://code.claude.com/docs/en/scheduled-tasks).
Do not assume local AWS profiles or local connectors exist in a cloud runner.

## State between runs

Under `${XDG_STATE_HOME:-$HOME/.local/state}/operate-app/<repo-id>/`, retain private
transcripts in `runs/`, owner update drafts in `updates/`, and an operator-maintained
`state.json`. The wrapper owns the lock and logs; the agent owns semantic state.
Do not create another source of truth in session memory.

Record only operational metadata, never secrets, personal data or raw payloads:

- last successful query end time per source and stage;
- last completed daily and weekly pass;
- open incident fingerprints, first/last seen, severity and recovery status;
- open and settled owner decisions, as described below;
- notification destination, last delivered fingerprint/time and failed delivery;
- current run's completed steps, pending work and proposed/merged/deployed revision.

Write state atomically while holding the wrapper lock. Advance a source cursor
only after its query completes successfully; preserve gaps on failures. Query a
small overlap for delayed ingestion and deduplicate by stable incident signature.
The first run uses an explicit bounded lookback and reports its coverage. A failed
notification is not delivered; retry within the approved channel's limits. Record
credential expiry once, then probe quietly and notify on recovery or changed impact.
Interactive mutating runs must coordinate with the scheduled runner before writing
shared state. `status` reads state without acquiring a writing role or changing it.

### Owner decisions

An update is read once, so a decision that lives only there gets lost.
`owner_decisions` in `state.json` is the list; the update quotes it. Each entry
has `id`, `raised` (date), `ask`, `recommendation` and `approval` (the exact
reply or action that settles it). If the file keeps decisions under another key,
move them here. The owner, or a session that reports to them, can read the list
for every app on the host:

```bash
jq -r '.owner_decisions[]? | [(input_filename | split("/")[-2]), .raised, (.ask // .id), .approval] | @tsv' \
  ~/.local/state/operate-app/*/state.json
```

- **Before asking,** look for the answer in what the run may already read. A
  server log can settle what an analytics tool can't.
- **Before listing,** check that each one is still open: the runbook's Authority
  table, `decisions.md`, pull requests merged since, and the setting itself.
  Answers often arrive in another session.
- **When settled,** move it to `owner_decisions_closed` with the date and how, and
  leave it out of the update. A session that gets an answer from the owner
  records it in the runbook or `decisions.md` the same day, so the next run finds
  it.

## Prompts

The wrapper supplies these tasks; it must not duplicate the workflow or broaden
authority. For another scheduler, use the same intent:

- **Daily:** load this skill and the repo runbook, do the daily pass under the
  Autonomy rules in `SKILL.md`, include weekly work when due, honor standing
  instructions and recorded approvals, save an update, and deliver only through an
  authorized destination. Ship reviewable work as PRs, merge and deploy where
  the runbook records that authority for scheduled runs, and leave only
  unapproved actions as concrete proposals.
- **Health:** load this skill and runbook, perform bounded read-only production
  triage, record health and incidents locally, and notify only through an already
  authorized channel when the interrupt criteria apply. Do not fix, merge or deploy.

## Daily run

1. **Resume.** Read runbook, previous update and state. Check the actual deployed
   revision and unfinished work; do not infer completion from yesterday's plan or
   from an update still marked in progress. Close owner decisions that have been
   settled. After missed runs, cover the whole gap, not just the last day.
2. **Schedules.** Inspect owned schedules and their last results, including missed
   or skipped runs. Renew only an authorized expiring schedule.
3. **Health.** Check each URL's expected status with a bounded timeout, health and
   release response, alarm history since the last check, last deploy and
   scheduled smoke history. A recovered smoke failure still needs triage. Select
   the correct account, region and stage.
4. **Errors.** Read backend errors, timeouts, throttles and queue age; frontend
   sanitized signatures and failed calls; CDN errors, database signals, quota and
   expiry warnings, and available cost data. Aggregate by release, route and code.
   Record count, first seen and impact; mark unknown causes as unknown.
5. **Usage.** Separate crawlers, monitors and probes from real clients first
   (see Machine clients in `observability.md`). Yesterday and trailing seven days versus the previous seven, with UTC
   windows: observed visitors/clients, channels, landing pages, funnel, retention
   where measurable, and revenue. Use configured first-party analytics, GA4 or
   Search Console only when available and authorized. Keep sources separate;
   missing data is not zero. Payment reconciliation reports aggregate mismatches
   from a scoped query, without returning customer records or fixing entitlements.
6. **Experiments.** Check guardrails and stop rules. Read out completed experiments;
   do not start another without a measurable question and sufficient traffic.
7. **Repair and improve.** Prioritize user harm, reproduce, fix and verify within
   authority. Tend this operation's open PRs first: CI, review comments,
   conflicts, and merging and deploying the ones the runbook lets this run
   merge. Then work the top of `backlog.md` and ship at least one improvement
   as described under Autonomy in `SKILL.md`: SEO, conversion, UX from the
   browser walk with screenshots, performance, tests or doc drift. Record
   anything blocked once, with the exact change or command needed.
8. **Browser.** Follow `browser-checks.md` on the applicable stages. Record missing
   browser access as incomplete coverage, not a successful walk.
9. **Record and report.** Update durable state, the local update, and relevant
   runbook, backlog, baseline and experiment files. Documentation changes use the
   normal review path; routine timestamps belong in local state. Finish the update
   after the post-deploy watch, with its result in place of "pending". Report using
   `SKILL.md` and record delivery separately from completion of the work.
10. **Pass on what you learned.** If this skill was wrong, silent or cost time, add
   a dated line to `skill-lessons.md` in the folder above this app's state: what
   happened, and what the skill should say. Facts about the app go in its runbook
   instead. Nothing to add is the usual case.

## Health check

Aim for five minutes of read-only triage: URLs, expected release, alarms, recent
error aggregates, invocation counts, scheduled smoke and stale monitoring. Check
an empty result as described under Check before you claim.
Known noise may be excluded only within its documented conditions and expiry;
a changed volume, release or impact reopens it.

Record new incidents for daily repair; interrupt for an unrecovered outage,
security signal or urgent decision through an authorized channel. Do not start
fixes or deployments from this mode. A request to repair switches to a separately
authorized repair task; it is not an implied side effect of the health schedule.

## Weekly pass

Add to the daily review, recording what was actually completed:

- Growth review, using the `operate-analytics` skill (`read`, with an `audit`
  first when the last one is over 30 days old) and `growth-and-revenue.md`: the funnel from landing to
  the value moment to payment (or to the core action when nothing is sold),
  this week against the last four. Name the one step losing the most people
  and what the evidence says about why. Re-rank `backlog.md` so next week's
  daily slices attack that step, and read out any experiment that reached its
  stop rule. If a step can't be counted yet, counting it with the analytics
  already in place is the top item. New events need the runbook's product-events
  row; authority to merge or push doesn't cover them. Stored identifiers or a new
  vendor are always an owner decision.

- Dependency and security updates: review relevant findings and changes; green
  automated PRs still follow merge authorization. Run focused scans, not an
  offensive test without scope. Security boundary escapes stop immediately.
- Cost by service and per core action, idle resources and quota headroom. Inspect
  infrastructure previews for drift within the permitted access scope.
- Full browser walk at desktop and phone widths, plus measured performance changes.
- Release safety: the date of the last rollback rehearsal, whether the release
  scripts changed since, and whether the gate still runs what production runs
  (`release-safety.md`).
- Recovery readiness: inspect backup age and prior restore evidence. An actual
  restore, access to its contents or resource deletion requires an approved drill,
  isolated destination, access restrictions and cleanup plan. Do not copy prod
  data into dev or onto the operator's machine.
- Housekeeping: only worktrees/resources this operation created, after checking
  dirty and unpushed work and the applicable deletion authorization.
- README, agent guidance and runbook against current behavior.

Include the week's numbers, shipped changes, experiment findings and next work in
the daily update. A blocked restore drill is a reported gap, not a passed check.

## Status mode

Read-only: health, metrics with freshness, incidents, experiments, owner decisions
and last schedule executions. Respond in the current conversation. Do not edit
state, renew timers, repair defects or deliver to an external channel.

## Measurement and prioritization

- Running JavaScript measures observed JS clients, not verified humans. Bots can
  run it and people can block it. Define bot filtering and label the remaining
  uncertainty. Do not infer users or retention from aggregate event counts.
- Exclude synthetic traffic and staff using explicit markers or known staff roles;
  geography cannot identify an owner. Avoid identifying people to improve a count.
- Name source, window, timezone and filters. Mark days before a filter existed.
  Do not silently replace an unavailable filtered metric with an unfiltered one.
- At low volume report counts and denominators, such as “7 of 31,” and avoid trend
  claims from a single day. Compare like weekdays and account for incomplete days.
- Rank improvements by observed impact, evidence and effort. If measurement is
  inadequate, improve it within the approved data policy; do not invent a finding.

## Check before you claim

- **"Zero" or "none".** Run the same query where the answer can't be zero: a wider
  window, a common event, or no filter. Look at the raw rows, not only the parsed
  number. If that is empty too, the query, field name, access or parsing is
  wrong, or this source never recorded it. Report "unknown" and try another source.
- **"Unused" or "safe to delete".** Finding no caller in the code isn't enough. Read
  the resource's own counters for at least 14 days: reads and writes, index
  scans, requests, last access, in every stage. Any use you can't explain means
  it is in use. Report what you measured ("no reads in 14 days, from ..."). Before
  proposing deletion, also check what depends on it, whether a copy exists, and
  whether removing it from the infrastructure code deletes the data. Deleting it
  is still an owner decision.
- **"No alarms".** The current state only describes now. An alarm that fired and
  recovered between runs reads OK, so read the alarm history.

## Interrupted or failed runs

Persist progress before a long phase; a killed process may not get a final write.
On resume, reconcile open PRs, CI and actual deployed revisions before retrying
mutations. Never retry a payment, message or deploy merely because its response
was lost. If one source or credential fails, complete independent checks and mark
the gap. Red CI on main blocks promotion. CI jobs that fail in seconds without
running a step, such as on a billing or spending limit, say nothing about the
code: don't keep retrying, raise it once with the owner, and use the runbook's
local gate and deploy path if it has one. Rerun what was blocked once CI is
back. Follow `SKILL.md` stop conditions for incidents; rollback remains subject
to its recorded authority and compatibility.
