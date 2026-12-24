# Runbook template

Copy to `docs/ops/runbook.md` in the app's repo and fill it in at bootstrap. It is
the first file every run reads, so keep it short and current. No secrets, no
personal data: name where a credential lives, never its value.

In a public repository, commit only what a stranger may read: commands, checks and
design. Usage, revenue, costs, account details, owner decisions, incidents and
unfixed weaknesses go in `private/` under the app's state directory, and the
runbook says so. Findings stay out of issues, commits and pull requests until the
fix is live.

Create beside it: `metrics.md` (definitions, baselines, budgets), `backlog.md`
(ranked, with evidence), `decisions.md` (dated, with how to undo), `analytics.md`
(what is measured and what isn't; template in the `operate-analytics` skill),
`experiments/` (one file each), and `checks.txt`.

`scripts/morning.sh` runs the checks in `checks.txt` at the start of each daily run.
One check a line, fields separated by spaces, `#` at the start of a comment line:

```text
# expected status; redirects are not followed
url 200 https://www.example.com/
url 308 https://example.com/
# status and the start of the body, such as the live release
live https://www.example.com/health
# profile and region: alarms now, and every change since the last good run
aws my-profile us-east-1
```

In a public repository, put only public addresses there. Account profiles go in a
second `checks.txt`, in the app's state directory; the script reads both.

```markdown
# <App> operations runbook

Last verified: <date>

## What this is
One paragraph: what the product does, for whom, the value moment, how it makes
money (or does not yet). Existing compatibility requirements.

## Owner and channels
- Owner: <role>, reads the daily update at: <channel or file>
- Interrupt channel (prod down, rollback, security, deadline): <channel>
- Delivery authorization: <source and scope; absent means local draft only>
- Owner's standing decisions and limits: <link to decisions.md entries>
- Exclude from traffic numbers: <how owners and synthetic traffic are identified>

## Authority
| Action | App / stage | Approval source | Limits / expiry |
| --- | --- | --- | --- |
| Merge / auto-merge | | unapproved until recorded | |
| Deploy / production writes | | unapproved until recorded | |
| Scheduled runs: roll back their own release when its live check fails | | unapproved until recorded | |
| Scheduled runs: how they ship (PRs for review, merge their own PRs after checks, or push to the default branch) | | unapproved until recorded | |
| Scheduled runs: reversible changes inside the budget (alarms, smoke checks, logging, copy) | | unapproved until recorded | |
| Scheduled runs: add first-party product events (a fixed name and details from a fixed list, such as placement, step, reason, channel or landing-page type, stored only in the app's own counter with the time, normalized path, device class and country, or counted from request lines in access logs the app already keeps) | | unapproved until recorded | Nothing sent to Google Analytics or any other vendor. No new cookie, browser storage, stored identifier, link to an account, free text or user content; nothing the privacy page doesn't already describe |
| Recurring schedule and execution policy | | unapproved until recorded | |
| External reports / urgent notices | | unapproved until recorded | |
| Spend / restore drills / cleanup | | unapproved until recorded | |

Record actual owner decisions, not inferred permission. Preserve requirements for
recent confirmation. Prepare blocked actions; continue independent authorized work.
Ask the owner the scheduled-run rows at bootstrap, before installing a
schedule: a run that may only open PRs needs an owner who reviews them, or its
work never reaches users.

## Stages and access
| Stage | URL | AWS profile / account alias | Region | Deployed by |
| --- | --- | --- | --- | --- |
| dev | | | | push to main |
| prod | | | | <promotion: branch, tag, or manual approval> |

- Login when credentials expire: `<command>` (needs a human: yes/no)
- Where secrets live: <SSM path / secret store>; how to list their names

## Path to prod
1. Worktree at <path convention>, branch off origin/main or the existing PR branch; no upstream tracking to main
2. Local gates: `<command>`
3. Draft PR and reviewers per repo rules; CI green: `<required checks>`
4. Authorized merge: `<command and approval>`; dev deploy: `<trigger and approval>`
5. Verify on dev: <what to look at>
6. Authorized promotion: `<commands pinned to the verified artifact/revision>`
7. After: smoke run `<where>`, then the error query for 15 minutes

Rollback: `<exact commands and authority>`; last verified in dev on <date>.
Compatible data/schema versions: <limits>; last good artifact: <how to find it>.
Never: <repo-specific rules: deploy locks, branches not to touch, files not to edit>

## Health
| Check | Expected |
| --- | --- |
| Addresses, redirect hosts and the health endpoint | as listed in `checks.txt` |
| Release in the health response | the last deploy |

- Alarms: `<command or dashboard>`
- Scheduled smoke: `<workflow name>`, every <n> minutes
- Dashboard: <link>

## Queries
- Backend errors: `<script> '<window>'`
- Frontend errors: `<script or query>`
- Traffic and usage: `<script>` (flags for excluding owners)
- Google Analytics / Search Console: <property id, how to reach it>
- Revenue and reconciliation: `<script>`
- Cost: `<command>`

## Critical paths (browser walk and smoke)
| Path | Steps | A user should see | Checked on |
| --- | --- | --- | --- |
| Core action, signed out | | | prod |
| Sign up and sign in | | | dev only |
| Upgrade and pay | | | dev, provider test mode |

Fixtures: <path>. Test users: <how seeded in dev and cleaned up>.
Production suite: <read-only subset and guards against writes>.

## Funnel and key numbers
Pointer to `metrics.md`. The one number that matters: <metric>, usual value <n>/day.

## Known noise
| Pattern | Evidence / scope | Volume threshold | Review expiry |
| --- | --- | --- | --- |

## Data inventory
| Data | Where | Why | Retention | Leaves AWS to |
| --- | --- | --- | --- | --- |

## Vendors and costs
| Service | For | Cost basis | Kill switch |
| --- | --- | --- | --- |

Monthly budget: <approved amount>, alerts at 50/80/100%.
Incident cost threshold: <absolute amount and comparison window>.

## Schedules
| What | Where | Last confirmed |
| --- | --- | --- |
| Smoke against prod | CI workflow `<name>` | |
| Daily run | systemd timer `operate-app-<repo-id>-daily` or alternate scheduler | |
| Health check | systemd timer `operate-app-<repo-id>-health` or alternate scheduler | |
| Weekly day | <weekday> | |

Operator host / checkout: <one designated host and canonical path>.
Repo id: <exact id printed by installer>; host timezone: <zone>.
Execution policy and credentials: <configured locations, never values>.
Transcript / update / state paths: <XDG state directory>.
Missed-run detection: <independent check, threshold, approved destination>.
Last manual health validation: <time, result and evidence>.
Last weekly completion: <state.json field>.
Query cursors and notice delivery: <state.json fields; advance only on success>.

## Incidents
Dated, three lines each: what users saw, cause, what now prevents it.
```
