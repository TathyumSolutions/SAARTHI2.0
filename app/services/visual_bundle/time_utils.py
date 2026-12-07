"""
Time helpers for the visual bundle: read a cell as a date, find the grain
of a time column (day / week / month / quarter / year) and turn a date into
a period key and a readable label.

Period keys are plain strings that sort chronologically ("2026-06",
"2026-Q2", "2026-W07", "2026-06-15", "2026") - the frontend computes the
same keys (app/static/js/visuals/format.js), so the two must stay in step.
"""
import re
from datetime import date, datetime, timedelta
from typing import Any, Iterable, List, Optional

GRAINS = ("day", "week", "month", "quarter", "year")

_ISO = re.compile(r"^\s*(\d{4})-(\d{1,2})(?:-(\d{1,2}))?(?:[ T].*)?$")
_YEAR_ONLY = re.compile(r"^\s*(\d{4})\s*$")
_QUARTER = re.compile(r"^\s*(\d{4})[\s-]*Q([1-4])\s*$", re.IGNORECASE)
_QUARTER_REV = re.compile(r"^\s*Q([1-4])[\s-]*(\d{4})\s*$", re.IGNORECASE)
_DMY = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON_YEAR = re.compile(r"^\s*([A-Za-z]{3})[A-Za-z]*[\s,-]+(\d{4})\s*$")
# Flask's jsonify writes datetimes as RFC 1123: "Mon, 01 Jun 2026 00:00:00 GMT"
_RFC1123 = re.compile(r"^\s*[A-Za-z]{3},\s+(\d{1,2})\s+([A-Za-z]{3})\s+(\d{4})")

MONTH_LABELS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _safe_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_time(value: Any, year_column: bool = False) -> Optional[date]:
    """A cell as a date, or None when it isn't one. A bare 4-digit number
    counts as a year only when the column is known to hold years."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if hasattr(value, "to_pydatetime"):  # pandas Timestamp
        try:
            return value.to_pydatetime().date()
        except Exception:
            return None
    if isinstance(value, (int, float)):
        if year_column and float(value).is_integer() and 1900 <= int(value) <= 2200:
            return date(int(value), 1, 1)
        return None
    text = str(value).strip()
    if not text:
        return None
    m = _ISO.match(text)
    if m:
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
    m = _QUARTER.match(text) or None
    if m:
        return date(int(m.group(1)), (int(m.group(2)) - 1) * 3 + 1, 1)
    m = _QUARTER_REV.match(text)
    if m:
        return date(int(m.group(2)), (int(m.group(1)) - 1) * 3 + 1, 1)
    m = _RFC1123.match(text)
    if m and m.group(2).lower() in _MONTHS:
        return _safe_date(int(m.group(3)), _MONTHS[m.group(2).lower()], int(m.group(1)))
    m = _MON_YEAR.match(text)
    if m and m.group(1).lower() in _MONTHS:
        return date(int(m.group(2)), _MONTHS[m.group(1).lower()], 1)
    m = _DMY.match(text)
    if m:
        return _safe_date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = _YEAR_ONLY.match(text)
    if m and year_column:
        return date(int(m.group(1)), 1, 1)
    return None


def is_quarter_text(values: Iterable[Any]) -> bool:
    vals = [v for v in values if v is not None]
    return bool(vals) and all(isinstance(v, str) and (_QUARTER.match(v) or _QUARTER_REV.match(v)) for v in vals)


def detect_grain(dates: List[date], column_name: str = "", quarter_text: bool = False) -> str:
    """The coarsest grain the dates are consistent with, helped by the
    column name ("month", "week", "quarter", "year")."""
    name = column_name.lower()
    if not dates:
        return "day"
    if quarter_text or "quarter" in name:
        return "quarter"
    if re.search(r"\byear\b|^year|year$|_yr$|^yr_|fiscal_year", name) and all(d.month == 1 and d.day == 1 for d in dates):
        return "year"
    if "week" in name:
        return "week"
    if all(d.day == 1 for d in dates):
        if all(d.month == 1 for d in dates) and len({d.year for d in dates}) > 1 and "month" not in name:
            return "year"
        if all(d.month in (1, 4, 7, 10) for d in dates) and "month" not in name and len(set(dates)) > 1 \
                and _all_three_months_apart(dates):
            return "quarter"
        return "month"
    if "month" in name:
        return "month"
    return "day"


def _all_three_months_apart(dates: List[date]) -> bool:
    keys = sorted({d.year * 12 + d.month - 1 for d in dates})
    return len(keys) > 1 and all((b - a) % 3 == 0 for a, b in zip(keys, keys[1:]))


def bucket_grain(grain: str, dates: List[date]) -> str:
    """The grain to chart at. Daily data spanning more than ~6 weeks reads
    better by week, and over ~6 months by month - one point per day becomes
    noise."""
    if grain not in ("day", "week") or not dates:
        return grain
    span = (max(dates) - min(dates)).days
    if span > 183:
        return "month"
    if grain == "day" and span > 45:
        return "week"
    return grain


def period_key(d: date, grain: str) -> str:
    if grain == "year":
        return f"{d.year:04d}"
    if grain == "quarter":
        return f"{d.year:04d}-Q{(d.month - 1) // 3 + 1}"
    if grain == "month":
        return f"{d.year:04d}-{d.month:02d}"
    if grain == "week":
        iso = d.isocalendar()
        return f"{iso[0]:04d}-W{iso[1]:02d}"
    return d.isoformat()


def period_label(key: str, grain: str) -> str:
    try:
        if grain == "month_of_year":
            return MONTH_LABELS[int(key) - 1]
        if grain == "quarter_of_year":
            return key
        if grain == "week_of_year":
            return f"Week {int(key[1:])}"
        if grain == "month":
            y, m = key.split("-")
            return f"{MONTH_LABELS[int(m) - 1]} {y}"
        if grain == "quarter":
            y, q = key.split("-")
            return f"{q} {y}"
        if grain == "week":
            y, w = key.split("-W")
            return f"Week {int(w)}, {y}"
        if grain == "day":
            d = date.fromisoformat(key)
            return f"{d.day} {MONTH_LABELS[d.month - 1]} {d.year}"
    except (ValueError, IndexError):
        pass
    return key


def step_period(key: str, grain: str, steps: int = 1) -> str:
    """The key `steps` periods after `key` (negative goes back)."""
    if grain == "month_of_year":
        return f"{int(key) + steps:02d}"
    if grain == "quarter_of_year":
        return f"Q{int(key[1:]) + steps}"
    if grain == "week_of_year":
        return f"W{int(key[1:]) + steps:02d}"
    if grain == "year":
        return f"{int(key) + steps:04d}"
    if grain == "quarter":
        y, q = key.split("-Q")
        idx = int(y) * 4 + int(q) - 1 + steps
        return f"{idx // 4:04d}-Q{idx % 4 + 1}"
    if grain == "month":
        y, m = key.split("-")
        idx = int(y) * 12 + int(m) - 1 + steps
        return f"{idx // 12:04d}-{idx % 12 + 1:02d}"
    if grain == "week":
        y, w = key.split("-W")
        d = date.fromisocalendar(int(y), int(w), 1) + timedelta(weeks=steps)
        return period_key(d, "week")
    return (date.fromisoformat(key) + timedelta(days=steps)).isoformat()


def periods_between(first: str, last: str, grain: str, limit: int = 1000) -> List[str]:
    """Every period key from first to last inclusive (capped)."""
    out = [first]
    while out[-1] < last and len(out) < limit:
        out.append(step_period(out[-1], grain))
    return out


def _period_start(key: str, grain: str) -> date:
    if grain == "year":
        return date(int(key), 1, 1)
    if grain == "quarter":
        y, q = key.split("-Q")
        return date(int(y), (int(q) - 1) * 3 + 1, 1)
    if grain == "month":
        y, m = key.split("-")
        return date(int(y), int(m), 1)
    if grain == "week":
        y, w = key.split("-W")
        return date.fromisocalendar(int(y), int(w), 1)
    return date.fromisoformat(key)


def period_bounds(key: str, grain: str):
    """(first day, last day) of the period `key`."""
    start = _period_start(key, grain)
    if grain == "day":
        return start, start
    return start, _period_start(step_period(key, grain), grain) - timedelta(days=1)
