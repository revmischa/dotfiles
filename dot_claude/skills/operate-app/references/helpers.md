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
- Starts fresh when its context passes about 200k tokens: writes the open items to
  a file first, and the new session begins from that. Every small check in a long
  session pays for all of it again.
- Settles questions that the runbook covers. An approval passed on by another
  agent is not the owner's approval. In a list of suggestions, head the column
  "suggested, not approved": a helper has read a bare "yes" there as permission.
- Stops a fix that keeps growing. When it needs a second review and is still getting
  bigger, ship the smallest part that covers the daily case and plan the rest.

## What a brief says

One deliverable per helper, written to a file as it goes. At about 200k tokens the
helper stops and reports what is left; the rest goes to a new helper. It can't see
its own size, so the rule alone doesn't hold: name a command in the brief that
prints it (the newest `usage` in its transcript), to run after each finished piece.

1. The problem and who it affects, and what is already known or ruled out.
2. What to read first: the runbook, repo guidance, the files that matter.
3. What is off limits, as exact paths or pages, and until when. Check the list:
   "everything in this file" often covers more than was meant.
4. Setup: its own worktree and branch from the default branch, its own scratch
   folder, tool paths, locks.
5. Limits: no push, deploy, production write, new data collection, spend,
   credentials or legal text. Live sites are read-only, with analytics blocked.
6. Proof: what to break on purpose, what to measure before and after, screenshots
   for anything visible.
7. What to send back, with a word limit: commits, evidence, what wasn't checked,
   what was left alone, questions with a recommendation.

## Sharing one machine

- Put full builds and browser suites behind a lock file (`flock <file> <command>`)
  and allow two at once at most.
- Give each helper its own scratch folder. In a shared one they overwrite each
  other's files.
- Tests on fixed ports fail, or test the other copy, when two runs share a machine.
  Give each run its own ports, or put them behind the lock too.
- Never end a check in `| tail` or another command that hides its exit code: a
  failed run then looks like a pass. Write the output to a file, check the exit
  code, then read the end of the file. A merge or release that depends on it belongs in
  the same command: `if gate > log 2>&1; then release; fi`.
- With `set -o pipefail`, `cmd | grep -q text` is false when `cmd` fails, even if the text
  was there. If a refusal is the expected answer, save the output first, then search it.
- Don't wait with `pgrep -f '<text>'`: it finds the waiting command itself and
  never ends. Match process names with `pgrep -x`, or wait on a lock. `pkill -f`
  kills its own shell the same way, and the rest of the command never runs.
- Shell aliases that ask before overwriting hang an unattended command. Use
  `command cp -f`, `command rm -f` and the like.
- Give every wait a time limit (`timeout 30m ...`), and look for commands that have
  waited for hours: a loop that can't end looks the same as a slow job.
- To squash a branch: `git reset --soft $(git merge-base HEAD origin/main)`, commit, then
  rebase. Resetting onto `origin/main` itself undoes whatever others merged meanwhile, and
  the checks still pass. Read the resulting list of files against what you changed.
- Before removing a worktree, check that this work created it and that nothing in it is
  uncommitted or unpushed.
- Stop only process ids you started. `pkill` and `killall` by name also reach the other
  sessions of the same user.
