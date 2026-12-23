# Reading the numbers

## Before comparing anything

- **Fresh?** The newest day is often partial, and Search Console runs about two
  days behind. Compare complete days only.
- **Really zero?** Run the same query where the answer can't be zero (a wider window,
  a common event, no filter) and look at the raw rows. If that is empty too, the
  query or the counter is broken. If only this event has never been recorded, its
  count is unknown, not zero: look for the action in the server log or the
  database before calling it a user problem.
- **Same thing?** Same filters, same weekdays, same length, same event definition.
  Check the definition log in `docs/ops/analytics.md` for a change inside the window,
  or the app's own analytics doc when there is no log yet.
- **Real visitors?** Before believing a jump, split it by country, browser and screen
  size. A tight cluster with no engagement is automated traffic. Exclude it, and
  restate the earlier windows and baseline with the same filter.
- **Same people?** A shift in channel or device mix moves the total without any
  step changing. Compare within a channel before blaming the page.
- **People or actions?** Say which. Events without a visitor key count actions, so
  "9 of 47 people" can't come from them. Only same-day steps can be joined when the
  key changes daily.
- **Still kept?** A window longer than the source's retention loses its oldest days.
- **Outside causes?** Holidays, an outage, a campaign, or a search engine update.
  Google lists its own at `https://status.search.google.com/incidents.json`; take
  the release date from the update's text, since `begin` can be the announcement.
- **Enough?** Under about 30 people at a step, report "9 of 47" and don't call a trend. Give a
  95% Wilson interval for any rate a decision rests on. If the intervals overlap
  heavily, the honest reading is "can't tell yet", with the date it will be readable.

State the window, timezone, source and filters with every number you report.

## Find the UX problem

1. Lay out the funnel with people at each step and the loss between steps. The
   largest loss in people is the first candidate, not the worst percentage.
2. Discount losses that are meant to happen. Someone who read the answer and left
   got what they came for.
3. Split the step by device, channel, landing page, and sample against own input.
   A leak on phones only is usually layout; from one landing page only, it is a
   mismatch between what the page promised and what it offers.
4. Look at what happens around it: failure reasons, retries, searches with no
   results, prompts shown just before, time spent.
5. Walk that exact path at that width, as a new visitor, with the cookie banner
   up. Common finds: the button is below the first screen, a banner covers it,
   sign-in comes before any value, a result nobody understands, an error that
   doesn't say what to do.
6. Propose the smallest change that would move that step. Name the number, the
   current value and the date.

**Reading prompts and walls.** Seen high and pressed low: wrong offer, moment or
wording. Pressed high and completed low: the next step asks too much. Reached by
few: it isn't the problem yet, whatever its rate.

**Reading features.** Zero use has three causes: nobody can find it, nobody wants
it, or the counter is broken. Check the counter first, then the path to it.
Removing a feature is an owner decision; bring the count and the upkeep cost.

## Find the workflow problem

- Where do people stop, by the last step reached? A step many skip should be
  optional or gone. A step many redo is unclear, or its result was poor.
- How long until the first useful result? Compare those who finished with those
  who didn't. A long wait shows as abandonment during it, not after it.
- Which limits stop people, and were they about to succeed?
- What do people do right after the result: share, save, redo, leave? The most used
  follow-up deserves the best place on the screen.
- What do people who came back or paid have in common in their first visit? Treat
  it as an idea to test, not a cause.
- For agents and API clients: which calls fail, which are repeated with small changes, which
  searches return nothing. Each is an unclear tool description or a missing answer.

## Say it so it gets done

One finding, one block, in `docs/ops/backlog.md`:

```
<Rank>. <What is wrong, in the user's terms>
   Evidence: <n of m people, window, source, filters; the split that located it>
   Likely cause: <what the walk showed>, or "unknown; next check is ..."
   Change: <smallest useful change>
   Judge: <metric> from <a> to <b>, on <date>; undo if <c>
```

Rank by people affected times value of the step, against effort. Keep an item
that failed, with its result, so it isn't tried again next quarter.

For experiments, follow the protocol in `operate-app/references/growth-and-revenue.md`.
Most small apps don't have the traffic for an A/B test; make the change clearly
better, compare matched weeks, and call it weak evidence.

## Traps

- Adding daily unique visitors to get a weekly number.
- A conversion rate that rose because low-intent traffic fell.
- Comparing a proxy count with a true count as if they were steps of one funnel.
- Dividing an action from several pages by the views of one page.
- Quoting accuracy from feedback when 1 in 80 people answered.
- Explaining a drop, or a zero, before checking that tracking still works.
