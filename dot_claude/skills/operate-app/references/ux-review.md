# UX review

Run a round in each weekly pass, and before and after any visible change. Look at pictures
of the real pages. Reading the code does not show what a visitor sees.

## Look

`scripts/shots.mjs <out dir> <url...>` takes the first screen and the whole page at phone
and desktop size, and counts words, screens, actions, font sizes and small text. It blocks
analytics and anything that would write, so looking isn't counted as a visit. Open the
pictures. Keep them with the counts, so the next round has something to compare with.
A row marked WRONG PAGE is an error page or a wrong address, not a finding. An empty box in
a full-page picture can be a part that only draws on screen: look at it live first.
Cut tall phone pages into sheets, or the text is too small to judge.
Point `PW_FROM` at one or more main checkouts, not at a feature worktree: those lose their
packages or get removed.

For each main page, answer from the first phone screen alone:

- What is this, and what do I do next? One main action; a second one only if it is quieter.
- What can go? Cut anything a visitor would not miss.
- What looks broken, cramped, empty or from another site: odd fonts, mixed button shapes,
  a cookie box over the content, half a screen of nothing above the heading?

Then walk the main task and count clicks, typed fields and waits to the goal. Each one has
to earn its place: use a default, ask later, or drop it.

## Text

- Say the plain fact, as a person would to a friend. Aim for under 60 words on the first
  phone screen outside menus.
- Remove slogans and filler: "seamless", "magical", "powerful", "unlock", "discover how",
  "not just X but Y", three adjectives in a row, a heading that repeats the button.
- Keep facts people decide on: price, limits, what happens to their data. Legal text and
  promises stay the owner's.
- Shorten every language together. Mark new phrases that a native speaker should read.

## Look and feel

Use the app's own colors and type. Three or four text sizes, one accent color, one button
shape, the same spacing everywhere. Real product pictures beat icons. Avoid the stock
generated look: purple gradients, glowing blobs, three equal cards with icons, badges on
everything. Check 320, 390, 768 and 1440 px, light and dark, keyboard focus, 44 px targets
and 4.5:1 contrast.

A change nobody can see in a before and after picture is a text edit, not a redesign: call
it that in the update.

Before pushing a new header, footer or template, search the built pages for names and
addresses: one copied line lands on every page. Contact links go to a role address or an issue
tracker, not to a person.

An existing main page keeps its look unless the owner asked for a redesign. Fix what is
broken, confusing or slow; send a bigger change as before and after pictures first, one part
at a time. Restyle freely only on new sites.

## Choose and finish

Rank by harm times visitors: a blocked task first, then confusion, then looks. Leave pages
alone while an experiment or a search reading runs on them. With few visitors, judge by the
pictures and the click count, and don't claim a conversion effect. Show before and after
pictures and counts in the update.
