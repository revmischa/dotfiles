# Analytics plan template

Copy to `docs/ops/analytics.md` in the app's repo. It says what is measured, how to
read it and what is missing. Baselines stay in `metrics.md`, ranked work in
`backlog.md`. If the app already has an analytics doc, link to it for the event
list and keep only the scorecard, funnel, gaps and definition log here.

```markdown
# <App> analytics

Last audit: <date>. Next: <date, at most 30 days later>.

## Questions we need answered
| Question | Decision it feeds | Answered by |
| --- | --- | --- |
| <Where do new visitors give up?> | <what to fix next> | <funnel section, or "not yet"> |

## How to read it
- Everything: `<command>` (needs <profile or role>; takes <time>)
- Dashboard: <url>, same code: yes / no
- Search: `gsc.py sc-domain:<domain> ...`, page types in `docs/ops/page-types.txt`
- Kept for: <source: days>, so windows longer than that are incomplete
- Counts: people or actions, by source; splits not available: <channel, device, ...>
- Exclusions: staff by <marker or account>, tests by <marker>, from <date>, covering <sources>

## Key number
<Name>: <exact definition>. Source: <source>. Misses: <what>. Baseline: see `metrics.md`.

## Funnel
| Step | Counted by | Since | Misses |
| --- | --- | --- | --- |
| Landed | | | |
| Saw the core feature | | | |
| Gave input | | | |
| Got the result | | | |
| Used the result (save, share, repeat) | | | |
| Saw an offer or a wall | | | |
| Started checkout | | | |
| Paid | <payment provider> | | |
| Came back | | | |

## Scorecard
Grades: good, partial, missing, unverified (say what blocked it), n/a (say why).

| Area | Grade | Evidence | Next |
| --- | --- | --- | --- |
| Key number | | | |
| Read path | | | |
| Acquisition | | | |
| Funnel | | | |
| Exposure | | | |
| Friction | | | |
| Workflow | | | |
| Outcome | | | |
| Feature use | | | |
| Search | | | |
| Trust | | | |
| Privacy | | | |

## Reconciliation
| Event | Truth | Window | Event count | True count | Why they differ |
| --- | --- | --- | --- | --- | --- |

## Gaps, ranked
1. <Gap>: blocks <decision>. Fix: <event, detail, read path>. Approval: covered by the product-events row / needed.

## Definition log
Changes that make numbers before and after a date not comparable.
| Date | Event or metric | What changed |
| --- | --- | --- |

## Waiting to be judged
| Change | Shipped | Metric, before | Judge on | Result |
| --- | --- | --- | --- | --- |
```
