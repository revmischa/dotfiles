"""Offline tests for gsc.py. Run: python3 scripts/test_gsc.py"""
import datetime as dt
import importlib.util
import io
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).parent
SOURCE = next(p for p in (HERE / "gsc.py", HERE / "executable_gsc.py") if p.exists())
spec = importlib.util.spec_from_file_location("gsc", SOURCE)
gsc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gsc)


def row(key, clicks, impressions, position):
    return {"keys": key if isinstance(key, list) else [key], "clicks": clicks, "impressions": impressions, "position": position}


class Fake(gsc.Client):
    """A client whose API answers come from a function of the request body."""

    def __init__(self, answer):
        self.site, self.base, self.answer, self.bodies = "sc-domain:example.com", "base", answer, []

    def call(self, method, url, json=None):
        self.bodies.append(json)
        return {"rows": self.answer(json)}


class Windows(unittest.TestCase):
    def test_same_weekdays_without_overlap(self):
        last = dt.date(2026, 3, 20)
        for days in (1, 5, 7, 10, 28):
            before, after = gsc.windows(last, days)
            self.assertEqual(after[1], last)
            self.assertEqual((after[1] - after[0]).days + 1, days)
            self.assertEqual(before[0].weekday(), after[0].weekday())
            self.assertLess(before[1], after[0])


class PageTypes(unittest.TestCase):
    def test_first_match_wins_then_first_segment(self):
        types = gsc.load_types(["# comment", "", "guide ^/docs/guides/", "docs ^/docs"])
        self.assertEqual(gsc.page_type("https://example.com/docs/guides/a", types), "guide")
        self.assertEqual(gsc.page_type("https://example.com/docs/b", types), "docs")
        self.assertEqual(gsc.page_type("https://example.com/shop/b?x=1", types), "/shop")
        self.assertEqual(gsc.page_type("https://example.com", types), "/")

    def test_language_prefix_keeps_the_section(self):
        self.assertEqual(gsc.page_type("https://example.com/uk/cards/a", []), "/uk/cards")
        self.assertEqual(gsc.page_type("https://example.com/uk", []), "/uk")
        self.assertEqual(gsc.page_type("https://example.com/faq/a", []), "/faq")

    def test_missing_file_is_a_message(self):
        args = gsc.parser().parse_args(["s", "compare", "--types", "/nonexistent/types"])
        with self.assertRaisesRegex(SystemExit, "can't read page types"):
            gsc.compare(Fake(lambda b: []), args)

    def test_bad_line_is_named(self):
        for bad in ("onlylabel", "label ("):
            with self.assertRaisesRegex(SystemExit, "line 2"):
                gsc.load_types(["ok ^/", bad])


class Opportunities(unittest.TestCase):
    def test_compares_with_other_rows_in_the_band(self):
        rows = [row("weak", 1, 1000, 7), row("typical", 30, 1000, 7), row("small", 0, 10, 7), row("alone", 0, 5000, 1)]
        found = gsc.missed_clicks(rows, 100)
        self.assertEqual([r["keys"][0] for _, r in found], ["weak"])
        self.assertAlmostEqual(found[0][0], 30 / 1010 * 1000 - 1)

    def test_every_position_has_a_band(self):
        self.assertEqual(gsc.band(1.0), 0)
        self.assertEqual(gsc.band(500), len(gsc.BANDS) - 1)


class Output(unittest.TestCase):
    def test_untrusted_text_stays_on_one_line(self):
        self.assertEqual(gsc.clean("a\nb\x1b[31m\tc"), "a?b?[31m?c")

    def test_coverage(self):
        self.assertIn("40%", gsc.coverage([row("a", 0, 40, 1)], row([], 0, 100, 1)))
        self.assertIn("no impressions", gsc.coverage([], gsc.NONE))

    def test_change(self):
        self.assertEqual([gsc.change(100, 80), gsc.change(0, 5)], ["-20%", "new"])


def run(answer, *argv):
    args = gsc.parser().parse_args(["s", *argv])
    out = io.StringIO()
    with redirect_stdout(out):
        args.run(Fake(answer), args)
    return out.getvalue()


def by_dimension(last, **rows):
    """Answers each dimension from `rows`, with data ending on `last`."""

    def answer(body):
        key = "_".join(body["dimensions"])
        if key == "date":
            return [row(str(last), 1, 100, 5)]
        return rows.get(key, [row([], 1, 100, 5)] if not key else [])

    return answer


TODAY = dt.date.today()
FRESH = TODAY - dt.timedelta(days=2)


class Freshness(unittest.TestCase):
    def test_a_site_that_vanished_is_not_no_change(self):
        for command in ("compare", "report", "opportunities"):
            self.assertIn("WARNING: no impressions since", run(by_dimension(TODAY - dt.timedelta(days=7)), command))
            self.assertNotIn("WARNING", run(by_dimension(FRESH), command))

    def test_window_past_the_data_is_flagged(self):
        day = lambda n: str(TODAY - dt.timedelta(days=n))
        flagged = run(by_dimension(FRESH), "compare", "--before", day(13), day(7), "--after", day(6), day(0))
        self.assertIn("missing days count as zero", flagged)
        self.assertNotIn("WARNING", run(by_dimension(FRESH), "compare", "--before", day(15), day(9), "--after", day(8), day(2)))


class Reports(unittest.TestCase):
    def test_coverage_only_where_it_means_something(self):
        rows = {"query": [row("q", 0, 50, 5)], "page_query": [row(["https://e.com/a", "q"], 0, 170, 5)]}
        self.assertIn("behind 50%", run(by_dimension(FRESH, **rows), "report", "--by", "query"))
        self.assertNotIn("behind", run(by_dimension(FRESH, **rows), "report", "--by", "query", "--query", "q"))
        self.assertNotIn("behind", run(by_dimension(FRESH, **rows), "report", "--by", "page,query"))

    def test_limit_applies_to_date_with_another_dimension(self):
        rows = [row([str(FRESH), f"https://e.com/{i}"], 0, 1, 1) for i in range(9)]
        self.assertIn("showing 5 of 9", run(by_dimension(FRESH, date_page=rows), "report", "--by", "date,page", "--limit", "5"))

    def test_ties_on_clicks_show_the_biggest_first(self):
        rows = [row("arg", 0, 3, 5), row("can", 0, 1454, 5), row("usa", 0, 700, 5)]
        out = run(by_dimension(FRESH, country=rows), "report", "--by", "country", "--limit", "1")
        self.assertIn("can", out)
        self.assertNotIn("arg", out)

    def test_lost_and_gained_follow_the_sign(self):
        def answer(body):
            if body["dimensions"] != ["page"]:
                return by_dimension(FRESH)(body)
            old = body["endDate"] != str(FRESH)
            return [row("https://e.com/up", 0, 100 if old else 300, 5)]

        lost, gained = run(answer, "compare").split("Lost the most")[1].split("Gained the most")
        self.assertIn("none", lost)
        self.assertIn("/up", gained)

    def test_hosts_stay_apart(self):
        pages = [row("https://e.com/", 0, 10, 5), row("https://www.e.com/a", 0, 10, 5), row("https://blog.e.com/", 0, 20, 5)]
        out = run(by_dimension(FRESH, page=pages), "compare")
        self.assertRegex(out, r"blog\.e\.com / +20")
        self.assertRegex(out, r"\n  e\.com / +10")
        self.assertNotIn("e.com", run(by_dimension(FRESH, page=pages[:2]), "compare").split("\n", 1)[1])

    def test_opportunities(self):
        pages = [row(f"https://e.com/{i}", 30, 1000, 7) for i in range(12)] + [row("https://e.com/weak", 1, 1000, 7)]
        pairs = [row(["near", "https://e.com/weak"], 0, 400, 9), row(["top", "https://e.com/1"], 9, 400, 1)]
        out = run(by_dimension(FRESH, page=pages, query_page=pairs), "opportunities")
        self.assertRegex(out.split("Almost ranking")[0], r"/weak")
        self.assertIn("near  ->  /weak", out)
        self.assertNotIn("top", out.split("CTR")[-1])

    def test_small_site_says_so(self):
        self.assertIn("Too few", run(by_dimension(FRESH, page=[row("https://e.com/", 1, 60, 5)]), "opportunities"))


class Plain(unittest.TestCase):
    """Commands that read one object, and errors."""

    def call(self, payload, *argv):
        fake = Fake(None)
        fake.call = lambda *a, **k: payload
        args = gsc.parser().parse_args(["s", *argv])
        out = io.StringIO()
        with redirect_stdout(out):
            args.run(fake, args)
        return out.getvalue()

    def test_empty_and_filled_answers(self):
        self.assertIn("No sitemap", self.call({}, "sitemaps"))
        self.assertIn("last read never", self.call({"sitemap": [{"path": "https://e.com/s.xml"}]}, "sitemaps"))
        self.assertIn("can't read any property", self.call({}, "sites"))
        self.assertIn("e.com  (owner)", self.call({"siteEntry": [{"siteUrl": "e.com", "permissionLevel": "owner"}]}, "sites"))
        self.assertIn("none that Google links", self.call({}, "inspect", "https://e.com/a"))

    def test_refusal_names_the_next_step(self):
        class Refused:
            status_code, reason = 403, "Forbidden"

            def json(self):
                return {"error": {"message": "no\naccess"}}

        client = Fake(None)
        client.failures = (ConnectionError,)
        client.http = type("Http", (), {"request": lambda *a, **k: Refused()})()
        with self.assertRaisesRegex(SystemExit, "403: no.access\n.*any sites"):
            gsc.Client.call(client, "GET", "url")
        client.http = type("Http", (), {"request": lambda *a, **k: (_ for _ in ()).throw(ConnectionError("down"))})()
        with self.assertRaisesRegex(SystemExit, "Could not reach"):
            gsc.Client.call(client, "GET", "url")


class Requests(unittest.TestCase):
    def test_limit_cuts_what_is_shown_not_what_is_counted(self):
        def answer(body):
            if body["dimensions"] == ["query"]:
                return [row(f"q{i}", 0, 10, 5) for i in range(6)]
            return [row([] if not body["dimensions"] else str(dt.date.today()), 0, 100, 5)]

        out = io.StringIO()
        with redirect_stdout(out):
            gsc.report(Fake(answer), gsc.parser().parse_args(["s", "report", "--by", "query", "--limit", "2"]))
        self.assertIn("behind 60%", out.getvalue())
        self.assertIn("showing 2 of 6 rows", out.getvalue())
        self.assertNotIn("q2", out.getvalue())

    def test_reads_every_page_of_rows(self):
        total = gsc.PAGE_SIZE + 3
        fake = Fake(lambda b: [row("p", 0, 1, 1)] * max(0, min(b["rowLimit"], total - b["startRow"])))
        self.assertEqual(len(fake.query("a", "b", ["page"])), total)
        self.assertEqual([b["startRow"] for b in fake.bodies], [0, gsc.PAGE_SIZE])

    def test_limit_is_one_request(self):
        fake = Fake(lambda b: [row("p", 0, 1, 1)] * b["rowLimit"])
        self.assertEqual(len(fake.query("a", "b", ["page"], 40)), 40)
        self.assertEqual(len(fake.bodies), 1)

    def test_no_recent_data_is_an_error_not_zero(self):
        with self.assertRaisesRegex(SystemExit, "no search data"):
            Fake(lambda b: []).last_day()

    def test_compare_prints_a_page_that_vanished(self):
        def answer(body):
            if body["dimensions"] == ["page"] and body["startDate"] == "2026-03-01":
                return [row("https://example.com/gone", 3, 90, 6)]
            return []

        args = gsc.parser().parse_args(["s", "compare", "--before", "2026-03-01", "2026-03-07", "--after", "2026-03-08", "2026-03-14"])
        out = io.StringIO()
        with redirect_stdout(out):
            gsc.compare(Fake(answer), args)
        self.assertRegex(out.getvalue(), r"90 ->\s+0 +6\.0 -> +- .*/gone")
        self.assertIn("-100%", out.getvalue())

    def test_one_window_alone_is_refused(self):
        args = gsc.parser().parse_args(["s", "compare", "--before", "2026-03-01", "2026-03-07"])
        with self.assertRaisesRegex(SystemExit, "together"):
            gsc.compare(Fake(lambda b: []), args)


if __name__ == "__main__":
    unittest.main()
