# Release safety

A change that would hurt users can't reach production without a person overriding
the check, and if one does, someone hears within minutes and the old version is
back within minutes. Quality gates (`quality-gates.md`) say what to test. This
file is about the release itself. For a new app, set it up before there is data
to lose.

## One command releases

Put the whole release in one script that people, CI and scheduled runs all use:

1. **Gate.** Types, lint, unit tests, the production build and browser tests
   against that build, side by side. Test a clean checkout of the commit, so
   uncommitted files and old packages can't make it pass. Aim for under five
   minutes; a slower gate gets skipped.
2. **Record the pass** against the exact code (a commit status, or a hash of the
   tree). The deploy step refuses code without one, wherever it was pushed from.
   That works without branch protection, and when hosted CI is down.
3. **Dev first**, with its own checks. An app without a dev stage gets one before
   its first real users.
4. **Guard.** Preview the infrastructure change and refuse it if anything that
   holds data or the site's address would be deleted, replaced or unprotected. A
   preview that fails or can't be read is a refusal too.
5. **Deploy what was tested**, not a second build, where the stack allows it.
6. **Wait until the site serves this version.** Every page or a version endpoint
   names its commit. A smoke run before that tests the old version.
7. **Check the live site** read-only, then watch errors for 15 minutes.

Before merging a new or changed live check, run it against dev and production. One that
passed locally can hold an address or a setting that only one of them has, and it then stops
the release halfway.

Run the live check early in every scheduled run too, even when nothing was
deployed. Content with an end date changes a page without a commit, and a check
that still expects it then blocks the next release. List dated blocks in the
runbook with the check or snapshot each one affects.

Give the steps before the deploy (installing packages, browsers, fonts) their own
time limits. Otherwise a slow mirror uses up the job's limit, and the job can be
stopped halfway through the deploy.

Allow one release at a time per app, from dev to the last live check, and merge
nothing during it: a docs-only merge between dev and production changes the tree,
and a check that compares the whole tree then refuses the release. Better, leave
docs out of what identifies the tested code. Overriding a check, or adding an exception to
the guard, is the owner's decision: write down the reason and who approved it. A
scheduled run never does either. Print the rollback command whenever a check fails after the deploy.

When a release clears the whole CDN, the next visitor to each page waits for a
server. Put small fixes into one release a day, clear only what changed where the
stack allows it, and compare speed only between periods with as many releases.

## Two ways back

| | Quick | Full |
| --- | --- | --- |
| What | Puts the previous server code and settings back over the running ones | Releases the previous version's files again through the normal path |
| Takes | Seconds | Minutes |
| Covers | The server only | Server, workers, crons and infrastructure code |
| Use | First, when pages are failing | Next, so the next release doesn't bring the fault back |

Both need a rollback approval recorded in the runbook. Ask for it at bootstrap and
pass it to `approve.sh --approve`, because the night a release breaks the site is
too late to ask. Without one, stop releasing, alert the owner at once with the
exact command, and keep watching. Quick and full for the same fault count as one
rollback under the stop conditions.

- Mark the version that was left as bad; the gate refuses it until the code
  changes.
- Where the default branch deploys, revert the bad commit on it. Where a separate
  release branch does, add a commit with the old files; an ordinary merge
  afterwards silently leaves out the commits that were rolled back, so release the
  default branch's exact files. Never force-push.
- A quick rollback changes settings behind the deploy tool's back, and the tool
  leaves alone what it believes is already right. Put the commit or build id in
  the server's environment, so every release writes all settings again.
- Run today's release scripts on the old code, not the scripts it came with.
- In a script with `pipefail`, don't pipe a long list into `grep -q`: it stops at
  the match, the first command fails, and a real release looks unknown. Test the
  script with a history as long as the real one.
- Neither way undoes data. Every release has to work with the data the next one
  writes (expand, migrate, contract).

**Rehearse both on dev**, and again after changing the release scripts. Load pages
once or twice a second throughout and record status and version; keep a list of
script and style files from a page opened before the switch and fetch them after.
Write down when the old version was first served, how many page loads failed, and
that going forward again works. To rehearse a script that pushes to a release
branch, run it in a clone whose `origin` is a local bare repository. A dry run
finds different faults: also try it on the oldest version it would offer, which
may no longer install or build.

## Data

- Turn on delete protection and point-in-time recovery when a store is created.
  Recovery only reaches back to the day it was switched on.
- Bucket versioning protects files the same way, but old versions outlive a user's
  delete. For personal files, agree the period with the owner and check the
  privacy text and account deletion first.
- `protect` in a deploy tool may only stop removing the whole app. Check what
  happens when one resource is renamed or taken out of the code.
- A copy in the same cloud account is lost with the account. Report that gap.
- With the owner's approval, do one restore drill per kind of store, with made-up
  data outside production, and time it. A restored table can come back without its expiry, recovery and protection.
- Restoring also brings back what people deleted on purpose. Look before putting
  rows or files back.

## Kit for AWS, SST and OpenNext

`assets/aws-safety/` holds the guard and the quick rollback. Copy the files to
`infra/safety/`, keep them the same everywhere, and run
`node --test infra/safety/guard-check.mjs infra/safety/rollback-check.mjs` in the
gate. The rest of the release command is yours to write for the app: the gate, its
record, the lock, waiting for the new version, the live check, the full rollback
and marking a version bad.

| File | Does | Set up |
| --- | --- | --- |
| `guard.mjs`, `guard.json` | Refuses a dangerous preview; also reads `pulumi preview --json` | Exceptions need a name, a reason and an end date |
| `protect.ts` | Second lock, inside the deploy tool | Import it inside `run()` in `sst.config.ts` and call `protectWhatHoldsData()` before anything is declared. It uses SST's globals, so leave it out of the app's own typecheck |
| `deploy.sh` | Preview, guard, deploy the same build | On the site: `buildCommand: process.env.SITE_PREBUILT ? "true" : undefined` |
| `rollback.mjs` | Quick rollback through numbered Lambda versions | On the site: `transform: { server: { versioning: true } }`, `RELEASE_SHA` in `environment`, and `assets.purge` left off so open tabs keep their files. Copy `rollback.example.json` to `rollback.json`; `ROLLBACK_CONFIG=<file>` points it at dev |

The first release with versions has nothing to go back to; the second does. Any
rule that deletes a bucket's files by age, a new one too, needs an exception in
`guard.json`. Removing a protected resource on purpose takes two releases: release
the protection, then remove it from the code.

## Tests that hold up a refactor

- Start from the bugs that reached production in the last 90 days: which test
  would have caught each, and does it exist now? Then cover flows that lose
  money, data or privacy.
- Test from the outside (pages, API answers, stored rows), so the inside can
  change freely.
- See every new test fail: break the code it guards, watch it go red, put it back.
- Run a new browser test ten times in a row before relying on it. No fixed sleeps.
- When a third party's own page is flaky, keep it out of the release gate and
  check it on a schedule.
- Run the gate on the same database driver as production, and change both in the
  same release.
- When a bug survives in "the same" value computed in two places, compute it once
  and test that both places agree.
