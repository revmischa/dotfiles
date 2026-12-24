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
3. **Dev first**, with its own checks, when there is a dev stage.
4. **Guard.** Preview the infrastructure change and refuse it if anything that
   holds data or the site's address would be deleted, replaced or unprotected. A
   preview that fails or can't be read is a refusal too.
5. **Deploy what was tested**, not a second build, where the stack allows it.
6. **Wait until the site serves this version.** Every page or a version endpoint
   names its commit. A smoke run before that tests the old version.
7. **Check the live site** read-only, then watch errors for 15 minutes.

Allow one release at a time per app. An override takes a written reason and is
logged. Print the rollback command whenever a check fails after the deploy.

## Two ways back

| | Quick | Full |
| --- | --- | --- |
| What | Puts the previous server code and settings back over the running ones | Releases the previous version's files again through the normal path |
| Takes | Seconds | Minutes |
| Covers | The server only | Server, workers, crons and infrastructure code |
| Use | First, when pages are failing | Next, so the next release doesn't bring the fault back |

- Mark the version that was left as bad; the gate refuses it until the code
  changes.
- Add a commit with the old files. Never force-push. After a rollback, an ordinary
  merge silently leaves out the commits that were rolled back, so release the
  default branch's exact files.
- Run today's release scripts on the old code, not the scripts it came with.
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

- Turn on delete protection, point-in-time recovery and bucket versioning when a
  store is created. Recovery only reaches back to the day it was switched on.
- `protect` in a deploy tool may only stop removing the whole app. Check what
  happens when one resource is renamed or taken out of the code.
- A copy in the same cloud account is lost with the account. Report that gap.
- Do one restore drill per kind of store with made-up data, and time it. A
  restored table can come back without its expiry, recovery and protection.
- Restoring also brings back what people deleted on purpose. Look before putting
  rows or files back.
- Versioned files outlive a user's delete. Check the privacy text and account
  deletion before turning versioning on for personal files.

## Kit for AWS, SST and OpenNext

`assets/aws-safety/` holds files that work in any such app. Copy them to
`infra/safety/`, keep them the same everywhere, and run
`node --test infra/safety/guard-check.mjs` in the gate.

| File | Does | Set up |
| --- | --- | --- |
| `guard.mjs`, `guard.json` | Refuses a dangerous preview; also reads `pulumi preview --json` | Exceptions need a name, a reason and an end date |
| `protect.ts` | Second lock, inside the deploy tool | Call `protectWhatHoldsData()` before anything is declared |
| `deploy.sh` | Preview, guard, deploy the same build | The site's `buildCommand` must do nothing when `SITE_PREBUILT` is set |
| `rollback.mjs` | Quick rollback through numbered Lambda versions | Publish versions on the server function (`versioning: true`); copy `rollback.example.json` to `rollback.json`; allow for deploys that keep old static files |

Removing a protected resource on purpose takes two releases: release the
protection, then remove it from the code.

Skip gradual traffic shifting at low traffic. If a tenth of ten minutes' traffic
is a few dozen requests, one failure can't be told from chance.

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
