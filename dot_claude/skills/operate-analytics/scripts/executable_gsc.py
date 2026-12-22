#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["google-auth>=2", "requests>=2"]
# ///
"""Read-only Search Console reports for one property.

  gsc.py SITE report [--by page] [--days 28] [--limit 40] [--page TEXT] [--query TEXT]
  gsc.py SITE compare [--days 7] [--types FILE] [--before START END --after START END]
  gsc.py SITE opportunities [--days 28] [--min-impressions 100]
  gsc.py SITE inspect URL [URL ...]
  gsc.py SITE sitemaps
  gsc.py any sites

SITE is the property, such as sc-domain:example.com or https://example.com/.
Credentials: GOOGLE_APPLICATION_CREDENTIALS, a service account key whose account
is a user on the property. Dates are Search Console's (Pacific time), inclusive.
"""
import argparse
import datetime as dt
import math
import re
import sys
from collections import defaultdict
from urllib.parse import quote, urlsplit

API = "https://www.googleapis.com/webmasters/v3/sites"
INSPECT = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
PAGE_SIZE = 25000
# Search Console normally runs two or three days behind. Older than this is news.
STALE_DAYS = 4
LOOKBACK = 14
NONE = {"clicks": 0, "impressions": 0, "position": 0}
# Upper edges of the position bands used for the property's own click-through curve.
BANDS = [1.5, 2.5, 3.5, 5.5, 8.5, 12.5, 20.5, math.inf]


def clean(text):
    """Queries and addresses come from strangers: keep them on one line, printable."""
    return "".join(c if c.isprintable() else "?" for c in text)[:200]


def path_of(url):
    parts = urlsplit(url)
    return (parts.path or "/") + ("?" + parts.query if parts.query else "")


def host_of(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


def labels(urls):
    """How to print each address: the path, with its host when there are several."""
    several = len({host_of(u) for u in urls}) > 1
    return {u: clean((host_of(u) if several else "") + path_of(u)) for u in urls}


def load_types(lines):
    """'label regex' a line, first match wins. Blank lines and # comments are skipped."""
    types = []
    for number, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            label, pattern = line.split(None, 1)
            types.append((label, re.compile(pattern)))
        except (ValueError, re.error) as e:
            raise SystemExit(f"page types line {number}: need 'label regex': {e}")
    return types


def page_type(url, types):
    path = path_of(url)
    for label, pattern in types:
        if pattern.search(path):
            return label
    parts = path.split("?")[0].strip("/").split("/")
    keep = 2 if re.fullmatch(r"[a-z]{2}(-[a-zA-Z]{2})?", parts[0]) else 1
    return "/" + "/".join(parts[:keep])


def windows(last, days):
    """The last `days` days ending at `last`, and the same weekdays before them."""
    after = (last - dt.timedelta(days=days - 1), last)
    shift = dt.timedelta(days=math.ceil(days / 7) * 7)
    return (after[0] - shift, after[1] - shift), after


def by_type(pages, types, several_hosts=False):
    groups = defaultdict(lambda: [0, 0, 0])
    for url, row in pages.items():
        group = groups[(host_of(url) + " " if several_hosts else "") + page_type(url, types)]
        group[0] += row["clicks"]
        group[1] += row["impressions"]
        group[2] += 1
    return groups


def change(before, after):
    return f"{(after - before) / before * 100:+.0f}%" if before else "new"


def band(position):
    return next(i for i, edge in enumerate(BANDS) if position < edge)


def missed_clicks(rows, minimum):
    """Rows whose clicks fall short of this property's own rate at that position.

    Each row is compared with the other rows in its band, so one page can't set
    its own standard."""
    totals = defaultdict(lambda: [0, 0])
    for r in rows:
        t = totals[band(r["position"])]
        t[0] += r["clicks"]
        t[1] += r["impressions"]
    found = []
    for r in rows:
        if r["impressions"] < minimum:
            continue
        clicks, impressions = totals[band(r["position"])]
        clicks, impressions = clicks - r["clicks"], impressions - r["impressions"]
        if impressions < minimum:
            continue
        missed = clicks / impressions * r["impressions"] - r["clicks"]
        if missed >= 1:
            found.append((missed, r))
    return sorted(found, key=lambda f: -f[0])


def stale(last, today):
    """Days without impressions have no rows, so a site that vanished looks like late data."""
    age = (today - last).days
    if age <= STALE_DAYS:
        return ""
    return f"WARNING: no impressions since {last}, {age} days ago. Check for an outage, deindexing or a reporting delay before reading anything below."


def coverage(rows, total):
    """Search Console leaves rare queries out of query rows. `rows` is every row it gave."""
    if not total["impressions"]:
        return "no impressions in this window"
    share = sum(r["impressions"] for r in rows) / total["impressions"]
    return f"Search Console names the queries behind {share:.0%} of these impressions and hides the rest"


class Client:
    def __init__(self, site):
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import AuthorizedSession
        from requests import RequestException

        self.failures = (GoogleAuthError, RequestException)
        try:
            creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
        except (GoogleAuthError, OSError, ValueError) as e:
            raise SystemExit(f"No usable credentials: {clean(str(e))}\nSet GOOGLE_APPLICATION_CREDENTIALS to the service account key's path. Scheduled runs don't inherit your shell's variables.")
        self.http = AuthorizedSession(creds)
        self.site = site
        self.base = f"{API}/{quote(site, safe='')}"

    def call(self, method, url, **kwargs):
        try:
            r = self.http.request(method, url, timeout=60, **kwargs)
        except self.failures as e:
            raise SystemExit(f"Could not reach Search Console: {clean(str(e))}")
        if r.status_code >= 400:
            try:
                message = r.json()["error"]["message"]
            except (ValueError, KeyError, TypeError):
                message = r.reason
            hint = "\nRun `gsc.py any sites` for the properties this account can read." if r.status_code in (403, 404) else ""
            raise SystemExit(f"Search Console answered {r.status_code}: {clean(str(message))}{hint}")
        return r.json()

    def query(self, start, end, dimensions, limit=None, filters=()):
        """All rows, or the first `limit`."""
        rows = []
        while limit is None or len(rows) < limit:
            size = PAGE_SIZE if limit is None else min(PAGE_SIZE, limit - len(rows))
            body = {"startDate": str(start), "endDate": str(end), "dimensions": dimensions, "rowLimit": size, "startRow": len(rows)}
            if filters:
                body["dimensionFilterGroups"] = [{"filters": list(filters)}]
            page = self.call("POST", f"{self.base}/searchAnalytics/query", json=body).get("rows", [])
            rows += page
            if len(page) < size:
                break
        return rows

    def total(self, start, end, filters=()):
        return (self.query(start, end, [], 1, filters) or [NONE])[0]

    def last_day(self):
        today = dt.date.today()
        rows = self.query(today - dt.timedelta(days=LOOKBACK), today, ["date"])
        if not rows:
            raise SystemExit(f"no search data in the last {LOOKBACK} days: check for an outage or deindexing. For an older window, use compare with --before and --after.")
        last = max(dt.date.fromisoformat(r["keys"][0]) for r in rows)
        if warning := stale(last, today):
            print(warning)
        return last


def line(r):
    ctr = r["clicks"] / r["impressions"] if r["impressions"] else 0
    return f"{r['clicks']:6.0f} {r['impressions']:8.0f} {ctr:6.1%} {r['position']:6.1f}"


def rank(p):
    return f"{p:5.1f}" if p else "    -"


HEADER = "clicks    impr.    CTR   pos."


def report(gsc, args):
    dimensions = args.by.split(",")
    filters = [{"dimension": d, "operator": "contains", "expression": v} for d, v in (("page", args.page), ("query", args.query)) if v]
    end = gsc.last_day()
    start = end - dt.timedelta(days=args.days - 1)
    rows = gsc.query(start, end, dimensions, None, filters)
    total = gsc.total(start, end, filters)
    print(f"{gsc.site}, {start} to {end}, by {args.by}\n{HEADER}\n{line(total)}  total")
    shown = sorted(rows, key=lambda r: r["keys"]) if dimensions == ["date"] else sorted(rows, key=lambda r: (-r["clicks"], -r["impressions"]))[: args.limit]
    if dimensions == ["query"] and not args.query:
        print(coverage(rows, total))
    if len(shown) < len(rows):
        print(f"showing {len(shown)} of {len(rows)} rows")
    for r in shown:
        print(f"{line(r)}  {clean(' | '.join(r['keys']))}")


def compare(gsc, args):
    types = []
    if args.types:
        try:
            with open(args.types) as f:
                types = load_types(f)
        except OSError as e:
            raise SystemExit(f"can't read page types: {e}")
    if bool(args.before) != bool(args.after):
        raise SystemExit("pass --before and --after together")
    if args.before:
        before, after = args.before, args.after
        # Only a window near today can run past the data.
        if after[1] > dt.date.today() - dt.timedelta(days=LOOKBACK) and after[1] > (last := gsc.last_day()):
            print(f"WARNING: data ends {last}, before the after window does. The missing days count as zero.")
    else:
        before, after = windows(gsc.last_day(), args.days)
    lengths = [(w[1] - w[0]).days + 1 for w in (before, after)]
    if min(lengths) < 1:
        raise SystemExit("a window ends before it starts")
    print(f"{gsc.site}\n        {HEADER}")
    for name, w in (("before", before), ("after", after)):
        print(f"{name:7s} {line(gsc.total(*w))}  {w[0]} to {w[1]}")
    if lengths[0] != lengths[1]:
        print("note: the windows have different lengths")

    a = {r["keys"][0]: r for r in gsc.query(*before, ["page"])}
    b = {r["keys"][0]: r for r in gsc.query(*after, ["page"])}
    name_of = labels(set(a) | set(b))
    several = len({host_of(u) for u in name_of}) > 1
    groups_a, groups_b = by_type(a, types, several), by_type(b, types, several)
    print("\nBy page type: impressions, clicks, pages shown")
    names = sorted(set(groups_a) | set(groups_b), key=lambda k: -(groups_a[k][1] + groups_b[k][1]))
    if len(names) > args.limit:
        print(f"  showing {args.limit} of {len(names)} types")
    for k in names[: args.limit]:
        x, y = groups_a[k], groups_b[k]
        print(f"  {clean(k):36s} {x[1]:7.0f} -> {y[1]:7.0f} ({change(x[1], y[1]):>5s})  {x[0]:5.0f} -> {y[0]:5.0f}  {x[2]:5d} -> {y[2]:5d}")

    delta = {u: b.get(u, NONE)["impressions"] - a.get(u, NONE)["impressions"] for u in name_of}
    moved = sorted(delta, key=lambda u: (delta[u], u))
    lost, gained = [u for u in moved if delta[u] < 0][:15], [u for u in moved[::-1] if delta[u] > 0][:10]
    for title, urls in (("Lost the most impressions", lost), ("Gained the most impressions", gained)):
        print(f"\n{title}: impressions, position, clicks" + ("" if urls else "\n  none"))
        for u in urls:
            x, y = a.get(u, NONE), b.get(u, NONE)
            print(f"  {x['impressions']:6.0f} -> {y['impressions']:6.0f}  {rank(x['position'])} -> {rank(y['position'])}  {x['clicks']:4.0f} -> {y['clicks']:4.0f}  {name_of[u]}")

    for dimension in ("device", "country"):
        x = {r["keys"][0]: r for r in gsc.query(*before, [dimension])}
        y = {r["keys"][0]: r for r in gsc.query(*after, [dimension])}
        print(f"\nBy {dimension}: impressions, clicks, position")
        for k in sorted(set(x) | set(y), key=lambda k: -(x.get(k, NONE)["impressions"] + y.get(k, NONE)["impressions"]))[:6]:
            p, q = x.get(k, NONE), y.get(k, NONE)
            print(f"  {clean(k):10s} {p['impressions']:7.0f} -> {q['impressions']:7.0f}  {p['clicks']:5.0f} -> {q['clicks']:5.0f}  {rank(p['position'])} -> {rank(q['position'])}")


def opportunities(gsc, args):
    end = gsc.last_day()
    start = end - dt.timedelta(days=args.days - 1)
    pages = gsc.query(start, end, ["page"])
    name_of = labels([r["keys"][0] for r in pages])
    enough = sum(r["impressions"] >= args.min_impressions for r in pages)
    print(f"{gsc.site}, {start} to {end}\n{enough} of {len(pages)} pages have {args.min_impressions} or more impressions")
    if enough < 10:
        print("Too few to compare well: try a lower --min-impressions or more --days.")
    print(f"\nShown but not clicked: pages below this property's own click rate at their position")
    print(f"missed {HEADER}")
    for missed, r in missed_clicks(pages, args.min_impressions)[: args.limit]:
        print(f"{missed:6.0f} {line(r)}  {name_of[r['keys'][0]]}")
    pairs = [r for r in gsc.query(start, end, ["query", "page"]) if 4.5 <= r["position"] <= 15.5 and r["impressions"] >= args.min_impressions / 2]
    print(f"\nAlmost ranking: queries at positions 5 to 15\n{HEADER}")
    for r in sorted(pairs, key=lambda r: -r["impressions"])[: args.limit]:
        print(f"{line(r)}  {clean(r['keys'][0])}  ->  {name_of.get(r['keys'][1]) or clean(r['keys'][1])}")


def inspect(gsc, args):
    for url in args.urls:
        data = gsc.call("POST", INSPECT, json={"inspectionUrl": url, "siteUrl": gsc.site})
        r = data.get("inspectionResult", {}).get("indexStatusResult", {})
        print(clean(url))
        for label, key in (("coverage", "coverageState"), ("last crawl", "lastCrawlTime"), ("fetch", "pageFetchState"), ("robots.txt", "robotsTxtState"), ("indexing", "indexingState"), ("Google's canonical", "googleCanonical"), ("our canonical", "userCanonical")):
            print(f"  {label:19s} {clean(str(r.get(key, 'none')))}")
        print(f"  {'sitemap':19s} {'found by Google in one' if r.get('sitemap') else 'none that Google links to this page'}")


def sitemaps(gsc, args):
    found = gsc.call("GET", f"{gsc.base}/sitemaps").get("sitemap", [])
    if not found:
        print("No sitemap is submitted for this property.")
    for s in found:
        print(f"{clean(s['path'])}\n  submitted {s.get('lastSubmitted', 'never')}, last read {s.get('lastDownloaded', 'never')}, errors {s.get('errors', 0)}, warnings {s.get('warnings', 0)}")


def sites(gsc, args):
    found = gsc.call("GET", API).get("siteEntry", [])
    if not found:
        print("This account can't read any property. The owner adds it as a user in Search Console.")
    for s in found:
        print(f"{clean(s['siteUrl'])}  ({clean(s['permissionLevel'])})")


def positive(text):
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("site")
    sub = p.add_subparsers(dest="command", required=True)
    day = dt.date.fromisoformat

    c = sub.add_parser("report")
    c.add_argument("--by", default="page", help="query, page, date, device, country; comma-separated to combine")
    c.add_argument("--days", type=positive, default=28)
    c.add_argument("--limit", type=positive, default=40)
    c.add_argument("--page", help="only pages whose address contains this")
    c.add_argument("--query", help="only queries containing this")
    c.set_defaults(run=report)

    c = sub.add_parser("compare")
    c.add_argument("--days", type=positive, default=7)
    c.add_argument("--types", help="file with 'label regex' lines")
    c.add_argument("--before", nargs=2, type=day, metavar=("START", "END"))
    c.add_argument("--after", nargs=2, type=day, metavar=("START", "END"))
    c.add_argument("--limit", type=positive, default=25)
    c.set_defaults(run=compare)

    c = sub.add_parser("opportunities")
    c.add_argument("--days", type=positive, default=28)
    c.add_argument("--min-impressions", type=positive, default=100)
    c.add_argument("--limit", type=positive, default=20)
    c.set_defaults(run=opportunities)

    c = sub.add_parser("inspect")
    c.add_argument("urls", nargs="+", metavar="URL")
    c.set_defaults(run=inspect)

    sub.add_parser("sitemaps").set_defaults(run=sitemaps)
    sub.add_parser("sites", help="properties this account can read; SITE is ignored").set_defaults(run=sites)
    return p


if __name__ == "__main__":
    arguments = parser().parse_args()
    try:
        arguments.run(Client(arguments.site), arguments)
    except BrokenPipeError:
        sys.exit(0)
