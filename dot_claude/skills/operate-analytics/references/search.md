# Search

Setup is the owner's step: add a service account as a user on the Search Console
property and record the path to its key in the runbook. The script is read-only:

```bash
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/key.json   # scheduled runs don't inherit yours
G=~/.claude/skills/operate-analytics/scripts/gsc.py   # needs uv
S=sc-domain:example.com
$G any sites                              # properties this account can read
$G $S report --by page --days 28          # also query, date, device, country, or page,query
$G $S compare                             # last 7 days with data against the 7 before
$G $S compare --types docs/ops/page-types.txt   # the same, grouped your way
$G $S opportunities                       # impressions with fewer clicks than the position earns
$G $S inspect https://example.com/page    # indexed? last crawl? which canonical?
$G $S sitemaps                            # submitted, read, errors
```

`page-types.txt` has one `label<space>regex` a line, matched against the path in
order. Group by template (product pages, guides, comparisons), because templates
rise and fall together. Without `--types`, pages are grouped by their first path
segment, after a language prefix such as `/uk/`.

`opportunities` compares a page with every other page at that position, whatever
its type, so check a template's own rate before calling its pages weak.

Heed its warnings. Days without impressions have no rows, so a site that dropped
out of search first looks like late data.

Work through it in this order:

1. **Can it be found?** Important pages indexed, with the canonical you intended. The
   sitemap submitted and fetched. Check the access logs for real crawler visits:
   a sitemap listed in `robots.txt` can go unread for months. No 404s from links or old addresses.
2. **Which group moved?** Compare by page type, then the pages that moved the most.
   Split new pages from old ones, since new pages often get a short trial and then settle.
3. **Position or demand?** Fewer impressions at the same position means fewer searches or a
   changed results page. A worse position means ranking. The fixes differ.
4. **Shown but not clicked.** Rewrite the title and description in the words people
   actually search for, taken from that page's queries. The page must deliver what the title says.
5. **Almost ranking.** Queries at positions 5 to 15 with real impressions: answer
   the question on the page, add internal links from strong pages, and use matching structured data.
6. **Landed but left.** Join landing pages to the funnel. A page that brings many
   visitors and starts few core actions needs a clearer next step, not more traffic.
7. **Assistants.** Which pages they cite and send people to, and what those visitors do. Check
   that their fetchers get a 200 and a page that reads well without JavaScript.

Judge a search change on the same pages and queries at similar positions, two to
four weeks later. Don't touch templates during a rolling core update; note the
date it completes and compare a week after. A 28-day total can hide a page that
went to zero last week, so always look by day before judging a page. Search
Console leaves rare queries out of query rows; `report --by query` prints how much
of the total it does name.
