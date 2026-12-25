# Routines

What each run does. Timers, exit codes and shipping authority are in `schedules.md`.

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
- **When the list passes about ten,** rank it instead of adding to the end: first
  what blocks money or leaves people exposed, then small safe items that one "yes"
  can cover, then what only the owner can do, with minutes for each. Number every
  row, so one short reply settles most of it.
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

Two rules for every command:

- The shell may be zsh with aliases. Put more than a one-liner in a `bash` script
  file, quote globs, and use `command ls`, `command mv -f` and `command rm -f`.
- Print counts and the first 40 lines; save the rest to a file. Everything printed
  is sent again with each later request.

1. **Resume.** Run this skill's `scripts/morning.sh <repo>`: runs since the last
   good one, commits, pull requests, CI, unfinished worktrees, addresses, alarm
   history, open decisions and the last update. `unknown` means that check didn't
   run: do it by hand. Then read the runbook, the backlog and `state.json`, one
   file per command. If `docs/ops/checks.txt` is missing, add it (format in
   `runbook-template.md`). Check the actual deployed revision; do not infer
   completion from yesterday's plan or from an update still marked in progress.
   Close owner decisions that have been settled. After missed runs, cover the
   whole gap, not just the last day.
2. **Schedules.** Inspect owned schedules and their last results, including missed
   or skipped runs. Renew only an authorized expiring schedule.
3. **Health.** From the step 1 report: each address's expected status, health and
   release response, and alarm history since the last good run. Add the last deploy
   and scheduled smoke history. A recovered smoke failure still needs triage. Select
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
   browser walk with screenshots (`ux-review.md`), performance, tests or doc drift. Record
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
