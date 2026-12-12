"""Turn what the GM types ("fri 7pm", "tomorrow 18:30", "in 2h") into a UTC datetime."""
import re
from datetime import date, datetime, timedelta, timezone, tzinfo

DAY_NAMES = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTH_NAMES = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
UNITS = {"d": "days", "h": "hours", "m": "minutes"}
REL_TOKEN = r"(\d+)\s*(d|days?|h|hrs?|hours?|m|mins?|minutes?)"

EXAMPLES = "Try `fri 7pm`, `tomorrow 18:30`, `12/14 7:30pm`, `2026-12-14 19:30` or `in 2h 30m`."


def parse_clock(text: str) -> tuple[int, int]:
    s = text.strip().lower().replace(".", "").replace(" ", "")
    if s == "noon":
        return 12, 0
    if s == "midnight":
        return 0, 0
    m = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?(am|pm|a|p)?", s)
    if not m or (m[2] is None and m[3] is None):
        raise ValueError(f"I couldn't read the time of day in `{text.strip() or '(nothing)'}`. {EXAMPLES}")
    hour, minute = int(m[1]), int(m[2] or 0)
    if m[3]:
        if not 1 <= hour <= 12:
            raise ValueError(f"`{text.strip()}` isn't a valid 12-hour time.")
        hour = hour % 12 + (12 if m[3].startswith("p") else 0)
    if hour > 23 or minute > 59:
        raise ValueError(f"`{text.strip()}` isn't a valid time.")
    return hour, minute


def _weekday(word: str) -> int | None:
    if word.isalpha() and len(word) >= 3:
        for i, name in enumerate(DAY_NAMES):
            if name.startswith(word[:3]):
                return i
    return None


def _make_date(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:
        raise ValueError(f"{year}-{month:02}-{day:02} isn't a real date.") from None


def parse_when(text: str, tz: tzinfo, now: datetime | None = None) -> datetime:
    """Return the moment as an aware UTC datetime. Raises ValueError with a message for the GM."""
    now_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_local = now_utc.astimezone(tz)
    s = text.lower().replace(",", " ")
    s = re.sub(r"\bat\b", " ", s)
    s = " ".join(s.split())
    if not s:
        raise ValueError(f"Say when to send it. {EXAMPLES}")

    # Relative: "in 2h 30m", "+90m"
    m = re.fullmatch(r"(?:in\s*|\+\s*)(.+)", s)
    if m:
        rest = m[1]
        if not re.fullmatch(rf"(?:{REL_TOKEN}\s*)+", rest):
            raise ValueError(f"I couldn't read `{text.strip()}`. {EXAMPLES}")
        delta = timedelta()
        for amount, unit in re.findall(REL_TOKEN, rest):
            delta += timedelta(**{UNITS[unit[0]]: int(amount)})
        return now_utc + delta

    first, _, rest = s.partition(" ")
    roll = None          # how to move forward if the result is already past
    day = None

    if first in ("today", "tonight"):
        day = now_local.date()
    elif first == "tomorrow":
        day = now_local.date() + timedelta(days=1)
    elif (wd := _weekday(first)) is not None:
        day = now_local.date() + timedelta(days=(wd - now_local.weekday()) % 7)
        roll = "week"
    elif first[:3] in MONTH_NAMES and first.isalpha():
        day_str, _, rest = rest.partition(" ")
        if not day_str.rstrip("stndrh").isdigit():
            raise ValueError(f"Which day of {first.title()}? {EXAMPLES}")
        day = _make_date(now_local.year, MONTH_NAMES.index(first[:3]) + 1, int(day_str.rstrip("stndrh")))
        roll = "year"
    elif dm := re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", first):
        day = _make_date(int(dm[1]), int(dm[2]), int(dm[3]))
    elif dm := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2}|\d{4}))?", first):
        if dm[3]:
            year = int(dm[3]) + (2000 if len(dm[3]) == 2 else 0)
            day = _make_date(year, int(dm[1]), int(dm[2]))
        else:
            day = _make_date(now_local.year, int(dm[1]), int(dm[2]))
            roll = "year"
    else:
        # Just a time of day: the next time the clock reads that.
        rest = s
        day = now_local.date()
        roll = "day"

    if not rest:
        raise ValueError(f"Add a time of day, e.g. `{first} 7pm`.")
    hour, minute = parse_clock(rest)

    def build(d: date) -> datetime:
        return datetime(d.year, d.month, d.day, hour, minute, tzinfo=tz).astimezone(timezone.utc)

    result = build(day)
    if result <= now_utc:
        if roll == "day":
            result = build(day + timedelta(days=1))
        elif roll == "week":
            result = build(day + timedelta(days=7))
        elif roll == "year":
            result = build(_make_date(day.year + 1, day.month, day.day))
    return result
