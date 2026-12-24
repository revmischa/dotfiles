# Working with helpers

For when one session leads and several agents work at once. Scheduled runs rarely
need this. Use a helper for work that stands on its own and takes more than a
handful of steps; do lookups and small fixes yourself.

## The lead

- Ships, where the runbook authorizes it. Helpers commit locally; the lead reads
  the diff, reruns the check that matters and releases, one per app at a time.
- Divides by files, not by topic. Two helpers in one repo each get folders the
  other stays out of, and one place to write requests for each other.
- Checks claims before repeating them. A helper reports a wrong finding as
  confidently as a right one. Reproduce anything surprising.
- Gives a clock time to stop, ahead of the next scheduled run, and makes sure
  nothing is left running.
- Settles questions that the runbook covers. An approval passed on by another
  agent is not the owner's approval.

## What a brief says

1. The problem and who it affects, and what is already known or ruled out.
2. What to read first: the runbook, repo guidance, the files that matter.
3. What is off limits, as exact paths or pages, and until when. Check the list:
   "everything in this file" often covers more than was meant.
4. Setup: its own worktree and branch from the default branch, tool paths, locks.
5. Limits: no push, deploy, production write, new data collection, spend,
   credentials or legal text. Live sites are read-only, with analytics blocked.
6. Proof: what to break on purpose, what to measure before and after, screenshots
   for anything visible.
7. What to send back, with a word limit: commits, evidence, what wasn't checked,
   what was left alone, questions with a recommendation.

## Sharing one machine

- Put full builds and browser suites behind a lock file (`flock <file> <command>`)
  and allow two at once at most.
- Don't wait with `pgrep -f '<text>'`: it finds the waiting command itself and
  never ends. Match process names with `pgrep -x`, or wait on a lock.
- Shell aliases that ask before overwriting hang an unattended command. Use
  `command cp -f` and the like.
- Before removing a worktree or stopping a process, check that this work created
  it and that nothing in it is uncommitted or unpushed.
