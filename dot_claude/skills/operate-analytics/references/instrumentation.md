# Instrumentation

These are designs, not approvals. Anything marked **owner decision** is outside
the standing approval in `SKILL.md`, and the rest still needs that approval.

## Choose where to count

Use the first source that answers the question. Each one down costs more to
build and collects more.

| Source | Good for | Blind spot |
| --- | --- | --- |
| Database rows | Sign-ups, saves, purchases, anything that must be right | Signed-out visitors; anything not stored |
| Access logs | Visits, landing pages, bots, crawlers, 404s, feature pages and API calls | In-page steps; cached assets are fetched once |
| First-party events | In-page steps, exposure, failures, placement | Blocked JavaScript |
| Search Console | Queries, impressions, position | About two days behind; hides rare queries |
| GA4 or similar | Sessions, engagement, geography, channel trends | Only visitors who accepted and don't block it |

Money and accounts always come from the database or the payment provider. An
analytics event for them exists to join the funnel, not to be the total.

A **counter with no input** is the cheapest event: an endpoint that takes nothing,
stores nothing and returns ok, so the access log line is the count. Prefer it for
a yes/no step when logs are already read. It can't carry a reason or placement.
Count only requests that succeeded: a refused call isn't a use.

A **proxy** (an asset download standing in for "ran the tool") is fine to start
with. Write down what it misses. A cached asset undercounts returning people, and
a preload counts people who did nothing.

## Name and shape events

- One typed `track(event, detail)` and one registry holding every event: name,
  plain-language label, what it means, allowed details, start date. The label is
  what the dashboard and reports show.
- New events go to the app's own counter only. If `track` also feeds GA4 or another
  vendor, give new events a function that doesn't. Sending one to a vendor is an
  **owner decision**. GA4 parameters can't be used in reports until they are
  registered as custom dimensions, and only from that day on, so ask for both
  together.
- Names are `object_action` in the user's terms: `photo_opened`, `plan_saved`.
  Use GA's recommended names where one fits (`sign_up`, `login`, `purchase`).
- Details come from a fixed list, and the server checks it. The useful ones are:
  - **placement**: which button or link (`hero`, `result_card`, `phone_bar`)
  - **step**: which step of the workflow
  - **reason**: why it failed or was refused (`too_large`, `limit_daily`, `no_match`)
  - **method** or **source**: own file or sample, email or passkey
  - **bucket**: size, duration or count, coarse
- Put the placement on the checkout event too, so a purchase can be credited to
  the button that led to it. Pass it along in the page, not in browser storage.
- Separate samples and demos from the user's own input. People trying a demo and
  people doing real work behave differently.
- Never change what an event means under the same name. Add a new name, or record
  the date and the change where the numbers are read.

## What to count in each area

**Funnel.** Landed, saw the core feature, started, gave input, got the result, did
something with it, saw an offer, opened checkout, paid, came back. "Gave input"
is the one most often missing, and without it a drop between seeing and finishing
has no explanation.

**Exposure.** Count an offer or prompt as seen when it was on screen for about a
second, once per page view, not when it was rendered below the fold.

**Friction.** Count what the user saw: validation refusals, limits, sign-in walls,
empty results, timeouts, unsupported files, each with a reason. Also retries of the same
action, and an expensive wait that was abandoned.

**Workflow.** For anything with more than two steps: each step opened, once per
page load (kept in memory, never stored); the step where Create or Submit was pressed; time from start to
result as a bucket; edits or redos after the result, which say the first result
wasn't good enough. For work that spans days, use the account's own rows.

**Search inside the product.** The term, how many results, and which position was
opened, sent once after typing pauses. Terms with no results are a list of what
to build. Terms are free text, so storing them is an **owner decision**, with a
stated retention. Counting searches with no results is not.

**Outcome.** Ask one question the user can answer in one tap, next to the result.
"Was this right?" fails when the result is "not sure"; ask what they know instead.
Count how often the question was shown, or a low answer count means nothing.
After a "no", ask what was missing from a fixed list. A comment box is an **owner
decision**.

**Return.** Accounts active again at least some hours after sign-up. With visitor
ids that rotate daily, return cannot be measured for signed-out people. Say so
instead of estimating.

**Acquisition.** Read campaign tags before the referrer, since assistants often
send a tag and no referrer. A visit with neither is "unknown or direct", not a
sign of brand awareness. Tag links in your own integrations and tool output.
Tags read from the address at sign-up are gone after one internal click, so
sources look direct. The fix is an **owner decision**, because it uses browser
storage and links history to an account: keep the first page, referring host and
tags of the first visit, plus the tags of the latest tagged visit, and save both
to the account at sign-up. First and last touch answer different questions.
In-app browsers (social apps) lose the referrer when the visitor switches to their
own browser; adding a source tag to the address there keeps it without storage.

**Machine clients.** Agents and API clients have their own funnel: connected,
listed, called, succeeded, called again. See Machine clients in
`operate-app/references/observability.md`.

## Deliver events reliably

- **Leaving the page loses events.** A click that also navigates (a plain link, a
  redirect to sign-in or checkout) can drop a queued hit. These are the most valuable steps in the
  funnel. Send first-party events with `navigator.sendBeacon`, falling back to
  `fetch` with `keepalive`. For a third-party tag, wait for its callback with a
  short timeout (about a second) before leaving. Test each step that leaves.
- **Client-side navigation is not a page load.** Count route changes, and check that
  a page view isn't sent twice on first load.
- **Decide what a repeat means.** Taps, drags and picks count once per page view
  and detail; purchases and saves count every time.
- **Tracking never breaks the page.** The page ignores errors and the response, and
  waits only for the bounded wait above. The server still rejects bad input and
  reports failed writes, or lost events go unnoticed.
- **Confirm the action, not the click.** Send `saved` after the server accepted it.
  Send `save_press` as a separate event when the gap between them matters.

## Ingest safely

The endpoint is public, so treat every field as hostile. Accept only registered
names, cap the body size, check the detail against its list, require same-origin,
rate limit, and drop declared bots. Store the time, name, detail, normalized
path, device class and country. Never store the IP or the raw user agent.

- **Normalize paths** on the way in. Drop the query and fragment and replace ids
  and tokens with placeholders, route by route. A share link's address is the key
  to it. A rule such as "mask long segments" also hides public pages with long names.
- **Counting visitors without identifying them:** a hash of IP and user agent with
  a secret salt that changes daily gives unique visitors per day. Daily uniques
  can't be added up into weekly uniques. It is still personal data in some
  jurisdictions, so introducing it is an **owner decision**.
- **Reduce referrers to a host.**

## Make it readable

Put the aggregation in pure functions that take rows and return counts. The admin
page and a command-line script both call them, so the owner and the agent can
never see different numbers. The script:

- takes `--days`, `--section`, `--json` and exclusion flags, and runs read-only
  with credentials the scheduled run has;
- prints the window, timezone, source and filters above each section;
- refuses or labels a window longer than the source keeps. Access and function logs
  often expire in 30 to 90 days, so an old week in a long window looks low. Save
  daily totals when trends matter for longer;
- says "unavailable" when a source or a filter fails. It never prints an unfiltered
  number where a filtered one was asked for, or zero for a failed query;
- covers the funnel in order with counts between steps, the feature table with
  unused ones marked, channels, landing pages, failures by reason, and accounts
  and revenue.

If the data sits in a database that scheduled runs can't query, the fix is
usually a narrow counts-only endpoint or a read-only role over the event tables,
never a copy of the admin's own access, which also reaches personal data.
Propose the exact command and scope; granting it is the owner's decision.

## Exclude what isn't an audience

- **Bots:** declared crawlers by user agent; "unverified" for browser user agents
  that never ran the page's JavaScript; scanners for clients that request probe
  paths. Report the three apart from people.
- **Staff:** known staff accounts, or a marker set on staff browsers with the
  owner's agreement. Filter by place only when the owner asks for it: it also hides real visitors there and
  misses staff elsewhere. State which sources the filter covers, and from what date.
- **Tests:** smoke suites and browser walks send a marker the counters drop. Without
  one, walk on dev or subtract by hand and say so.

## Tests worth having

- Events the browser sends equal the events the server accepts.
- Every registered event has a label and appears in the read path.
- Only events the owner approved for a vendor reach that vendor's tag.
- Path normalization removes ids and tokens and keeps public pages apart, using real routes.
- Bot and channel classification, using user agents and referrers from the logs.
- A step that leaves the page still delivers its event, in a real browser.
- Aggregation on fixed rows: window edges, distinct counts, empty input.
