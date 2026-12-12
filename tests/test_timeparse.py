"""Unit tests for timeparse.py. Run from the project folder:

    .venv\\Scripts\\python -m unittest -v
"""
import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from timeparse import parse_clock, parse_when

LA = ZoneInfo("America/Los_Angeles")
# Fixed "now": Saturday 2026-12-12, 10:00 in Los Angeles (PST, UTC-8).
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=LA)


def local(text: str, now: datetime = NOW, tz=LA) -> datetime:
    """parse_when, converted back to local time so expectations read naturally."""
    result = parse_when(text, tz, now)
    assert result.tzinfo is not None and result.utcoffset() == timedelta(0), "must return aware UTC"
    return result.astimezone(tz).replace(tzinfo=None)


def dt(*args) -> datetime:
    return datetime(*args)


class ParseClockTests(unittest.TestCase):
    def test_valid(self):
        cases = {
            "7pm": (19, 0), "7 pm": (19, 0), "7p": (19, 0), "7 p.m.": (19, 0), "7PM": (19, 0),
            "7:30pm": (19, 30), "7:30 am": (7, 30), "12am": (0, 0), "12pm": (12, 0),
            "12:15am": (0, 15), "19:00": (19, 0), "0:05": (0, 5), "23:59": (23, 59),
            "noon": (12, 0), "midnight": (0, 0), " 9am ": (9, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_clock(text), expected)

    def test_invalid(self):
        for text in ["7", "", "abc", "13pm", "0am", "24:00", "7:60", "7:5pm", "123pm", "7.30pm"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_clock(text)


class RelativeTests(unittest.TestCase):
    def test_relative(self):
        cases = {
            "in 2h": timedelta(hours=2),
            "in 2h 30m": timedelta(hours=2, minutes=30),
            "in 2h30m": timedelta(hours=2, minutes=30),
            "+90m": timedelta(minutes=90),
            "+ 90 mins": timedelta(minutes=90),
            "in 90 minutes": timedelta(minutes=90),
            "in 1 day": timedelta(days=1),
            "in 2 days 3 hours": timedelta(days=2, hours=3),
            "in 1 hr": timedelta(hours=1),
            "IN 2H": timedelta(hours=2),
        }
        for text, delta in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_when(text, LA, NOW), NOW.astimezone(timezone.utc) + delta)

    def test_relative_invalid(self):
        for text in ["in", "in soon", "in 2 weeks", "+", "in 2h and 5m"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_when(text, LA, NOW)


class TimeOnlyTests(unittest.TestCase):
    def test_later_today(self):
        self.assertEqual(local("7pm"), dt(2026, 12, 12, 19, 0))
        self.assertEqual(local("19:30"), dt(2026, 12, 12, 19, 30))
        self.assertEqual(local("noon"), dt(2026, 12, 12, 12, 0))

    def test_already_passed_rolls_to_tomorrow(self):
        self.assertEqual(local("9am"), dt(2026, 12, 13, 9, 0))
        self.assertEqual(local("10am"), dt(2026, 12, 13, 10, 0))  # exactly now counts as passed
        self.assertEqual(local("midnight"), dt(2026, 12, 13, 0, 0))

    def test_at_prefix(self):
        self.assertEqual(local("at 7pm"), dt(2026, 12, 12, 19, 0))


class DayWordTests(unittest.TestCase):
    def test_today_tonight_tomorrow(self):
        self.assertEqual(local("today 7pm"), dt(2026, 12, 12, 19, 0))
        self.assertEqual(local("tonight 9pm"), dt(2026, 12, 12, 21, 0))
        self.assertEqual(local("tomorrow 18:30"), dt(2026, 12, 13, 18, 30))
        self.assertEqual(local("tomorrow at 9am"), dt(2026, 12, 13, 9, 0))

    def test_today_in_the_past_is_not_rolled(self):
        # The bot rejects past times with "has already passed"; the parser shouldn't silently move it.
        self.assertEqual(local("today 9am"), dt(2026, 12, 12, 9, 0))

    def test_date_without_time_suggests_the_whole_date(self):
        cases = {
            "tomorrow": "`tomorrow 7pm`",
            "today": "`today 7pm`",
            "fri": "`fri 7pm`",
            "dec 14": "`dec 14 7pm`",
            "Dec 14th": "`dec 14th 7pm`",
            "12/14": "`12/14 7pm`",
            "2026-12-14": "`2026-12-14 7pm`",
        }
        for text, suggestion in cases.items():
            with self.subTest(text=text):
                with self.assertRaises(ValueError) as caught:
                    parse_when(text, LA, NOW)
                self.assertIn("Add a time of day", str(caught.exception))
                self.assertIn(suggestion, str(caught.exception))


class WeekdayTests(unittest.TestCase):
    def test_upcoming_weekdays(self):
        # NOW is Saturday 2026-12-12.
        cases = {
            "sun 7pm": dt(2026, 12, 13, 19, 0),
            "mon 7pm": dt(2026, 12, 14, 19, 0),
            "tues 7pm": dt(2026, 12, 15, 19, 0),
            "wednesday 7pm": dt(2026, 12, 16, 19, 0),
            "thu 7pm": dt(2026, 12, 17, 19, 0),
            "fri 7pm": dt(2026, 12, 18, 19, 0),
            "friday at 19:00": dt(2026, 12, 18, 19, 0),
            "Friday, 7pm": dt(2026, 12, 18, 19, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(local(text), expected)

    def test_same_weekday(self):
        self.assertEqual(local("sat 7pm"), dt(2026, 12, 12, 19, 0))   # later today
        self.assertEqual(local("sat 9am"), dt(2026, 12, 19, 9, 0))    # passed: next week

    def test_sat_at_is_not_mangled(self):
        # "at" removal must not eat the "at" inside "sat".
        self.assertEqual(local("sat at 7pm"), dt(2026, 12, 12, 19, 0))
        self.assertEqual(local("saturday at 7pm"), dt(2026, 12, 12, 19, 0))


class DateTests(unittest.TestCase):
    def test_month_names(self):
        cases = {
            "dec 14 7pm": dt(2026, 12, 14, 19, 0),
            "december 14 7pm": dt(2026, 12, 14, 19, 0),
            "dec 14th 7:30pm": dt(2026, 12, 14, 19, 30),
            "jan 1st noon": dt(2027, 1, 1, 12, 0),   # already passed this year: next year
            "dec 1 7pm": dt(2027, 12, 1, 19, 0),
            "Dec 12, 7pm": dt(2026, 12, 12, 19, 0),
            "dec 2nd 7pm": dt(2027, 12, 2, 19, 0),
            "mar 3rd 7pm": dt(2027, 3, 3, 19, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(local(text), expected)

    def test_month_name_errors(self):
        with self.assertRaisesRegex(ValueError, "Which day of Dec"):
            parse_when("dec 7pm", LA, NOW)
        with self.assertRaisesRegex(ValueError, "isn't a real date"):
            parse_when("feb 30 7pm", LA, NOW)

    def test_slash_dates(self):
        cases = {
            "12/14 7:30pm": dt(2026, 12, 14, 19, 30),
            "12-14 7pm": dt(2026, 12, 14, 19, 0),
            "1/5 7pm": dt(2027, 1, 5, 19, 0),          # passed this year: next year
            "12/14/26 7pm": dt(2026, 12, 14, 19, 0),
            "12/14/2027 7pm": dt(2027, 12, 14, 19, 0),
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(local(text), expected)

    def test_explicit_year_in_the_past_is_not_rolled(self):
        self.assertEqual(local("1/5/2026 7pm"), dt(2026, 1, 5, 19, 0))
        self.assertEqual(local("2026-01-05 7pm"), dt(2026, 1, 5, 19, 0))

    def test_iso_dates(self):
        self.assertEqual(local("2026-12-14 19:30"), dt(2026, 12, 14, 19, 30))
        self.assertEqual(local("2027-2-3 7pm"), dt(2027, 2, 3, 19, 0))

    def test_invalid_dates(self):
        for text in ["13/1 7pm", "2/30 7pm", "2026-13-01 7pm", "2026-02-29 7pm"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(ValueError, "isn't a real date"):
                    parse_when(text, LA, NOW)


class TimeZoneTests(unittest.TestCase):
    def test_result_is_utc(self):
        result = parse_when("fri 7pm", LA, NOW)
        self.assertEqual(result, datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc))  # 19:00 PST = 03:00 UTC

    def test_other_time_zone(self):
        berlin = ZoneInfo("Europe/Berlin")
        self.assertEqual(parse_when("tomorrow 19:00", berlin, NOW),
                         datetime(2026, 12, 13, 18, 0, tzinfo=timezone.utc))  # 19:00 CET = 18:00 UTC

    def test_today_uses_local_date_not_utc(self):
        # 23:00 Friday in LA is already Saturday in UTC; "tomorrow" must still mean Saturday.
        late = datetime(2026, 12, 11, 23, 0, tzinfo=LA)
        self.assertEqual(local("tomorrow 9am", now=late), dt(2026, 12, 12, 9, 0))
        self.assertEqual(local("today 11:30pm", now=late), dt(2026, 12, 11, 23, 30))

    def test_now_in_any_zone(self):
        # The caller may pass "now" in UTC; results must not change.
        self.assertEqual(local("fri 7pm", now=NOW.astimezone(timezone.utc)), dt(2026, 12, 18, 19, 0))

    def test_across_dst_start(self):
        # US DST starts Sunday 2027-03-14. A weekday time after it keeps its local wall-clock time.
        before = datetime(2027, 3, 12, 10, 0, tzinfo=LA)
        result = parse_when("mon 7pm", LA, before)
        self.assertEqual(result, datetime(2027, 3, 16, 2, 0, tzinfo=timezone.utc))  # 19:00 PDT = 02:00 UTC

    def test_relative_is_exact_across_dst(self):
        # "in 24h" is 24 real hours, even though the local clock jumps.
        before = datetime(2027, 3, 13, 12, 0, tzinfo=LA)
        result = parse_when("in 24h", LA, before)
        self.assertEqual(result - before, timedelta(hours=24))
        self.assertEqual(result.astimezone(LA).hour, 13)


class EmptyAndGarbageTests(unittest.TestCase):
    def test_empty(self):
        for text in ["", "   ", ","]:
            with self.subTest(text=repr(text)):
                with self.assertRaisesRegex(ValueError, "Say when"):
                    parse_when(text, LA, NOW)

    def test_garbage(self):
        for text in ["soon", "next week", "7", "fri seven", "14 dec 7pm"]:
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    parse_when(text, LA, NOW)


if __name__ == "__main__":
    unittest.main()
