"""
Calendar periods stored as numbers.

SQL often returns a period as numbers - EXTRACT(MONTH ...) gives month = 6,
next to year = 2026 - or as yyyymm = 202606. Charted as-is, "month" is
taken for a measure and summed ("Month by Region" bars of ~300), and
2025-12 sorts after 2026-01. Here such columns are recognised as *parts*
of one period, and combined into a single virtual time column:

    year + month    -> "2026-06"  (grain month)
    year + quarter  -> "2026-Q2"  (grain quarter)
    year + week     -> "2026-W07" (grain week)
    yyyymm          -> "2026-06"  (grain month)
    month alone     -> "06"       (grain month_of_year - no year to place it in)
    quarter alone   -> "Q2"       (grain quarter_of_year)
    week alone      -> "W07"      (grain week_of_year)

The frontend builds the same keys (app/static/js/visuals/format.js,
compositeKey) from the same `parts`.
"""
import re
from datetime import date
from typing import Any, Dict, List, Optional

PERIOD_COLUMN = "__period__"

_PART_NAME = re.compile(
    r"(^|_)(?P<kind>month|mth|mon|quarter|qtr|week|wk)(_?(num|no|number|of_year|nbr))?$|^(?P<ym>yyyymm|year_?month|yearmonth|ym)$",
    re.IGNORECASE,
)
_KIND = {"month": "month", "mth": "month", "mon": "month", "quarter": "quarter", "qtr": "quarter",
         "week": "week", "wk": "week"}
_RANGE = {"month": (1, 12), "quarter": (1, 4), "week": (1, 53)}

OF_YEAR = {"month": "month_of_year", "quarter": "quarter_of_year", "week": "week_of_year"}
_LABEL = {"month": "Month", "quarter": "Quarter", "week": "Week"}


def detect_period_part(col: str, numbers: List[float]) -> Optional[str]:
    """month / quarter / week / yyyymm when a numeric column named like a
    period holds values in that period's range; else None."""
    m = _PART_NAME.search(col)
    if not m or not numbers or not all(float(x).is_integer() for x in numbers):
        return None
    if m.group("ym"):
        ok = all(190001 <= x <= 220012 and 1 <= int(x) % 100 <= 12 for x in numbers)
        return "yyyymm" if ok else None
    kind = _KIND[m.group("kind").lower()]
    if kind == "month" and all(190001 <= x <= 220012 and 1 <= int(x) % 100 <= 12 for x in numbers):
        return "yyyymm"  # month = 202606
    lo, hi = _RANGE[kind]
    return kind if all(lo <= x <= hi for x in numbers) else None


def combine_parts(profiles: List[Any]) -> Optional[Any]:
    """A virtual period ColumnProfile built from numeric period parts, or
    None when there are none (or a real date column is already present).
    A year column paired into it becomes a `time_part` itself."""
    from .column_profiler import ColumnProfile  # local: avoids an import cycle

    if any(p.role == "time" and p.part is None for p in profiles):
        return None  # a real date/period column wins
    parts = {p.part: p for p in profiles if p.role == "time_part" and p.part}
    year = next((p for p in profiles if p.part == "year"), None)

    if "yyyymm" in parts:
        src = {"yyyymm": parts["yyyymm"].name}
        grain, label = "month", "Month"
    else:
        kind = next((k for k in ("month", "quarter", "week") if k in parts), None)
        if not kind:
            return None
        src = {kind: parts[kind].name}
        if year is not None:
            src["year"] = year.name
            year.role = "time_part"
            grain = kind
        else:
            grain = OF_YEAR[kind]
        label = _LABEL[kind]

    distinct = max(p.distinct for p in profiles if p.name in src.values())
    return ColumnProfile(
        name=PERIOD_COLUMN, label=label, role="time", dtype="date", distinct=distinct, nulls=0,
        format="date", grain=grain, bucket=grain, parts=src, virtual=True,
        mentioned_at=min((p.mentioned_at for p in profiles if p.name in src.values() and p.mentioned_at is not None),
                         default=None),
    )


def _int(v: Any) -> Optional[int]:
    try:
        f = float(str(v).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return int(f) if f.is_integer() else None


def composite_key(row: Dict[str, Any], parts: Dict[str, str]) -> Optional[str]:
    """The period key of one row (see module docstring)."""
    if "yyyymm" in parts:
        v = _int(row.get(parts["yyyymm"]))
        return None if v is None else f"{v // 100:04d}-{v % 100:02d}"
    year = _int(row.get(parts["year"])) if "year" in parts else None
    for kind in ("month", "quarter", "week"):
        if kind in parts:
            v = _int(row.get(parts[kind]))
            if v is None or ("year" in parts and year is None):
                return None
            if kind == "month":
                return f"{year:04d}-{v:02d}" if year is not None else f"{v:02d}"
            if kind == "quarter":
                return f"{year:04d}-Q{v}" if year is not None else f"Q{v}"
            return f"{year:04d}-W{v:02d}" if year is not None else f"W{v:02d}"
    return None


def key_to_date(key: str, grain: str) -> Optional[date]:
    """First day of a period key with a year in it (None for *_of_year)."""
    from .time_utils import _period_start
    if grain.endswith("_of_year"):
        return None
    try:
        return _period_start(key, grain)
    except (ValueError, IndexError):
        return None


def period_of(row: Dict[str, Any], profile: Any) -> Optional[str]:
    """The period key (at the profile's chart grain) of one row."""
    from .time_utils import parse_time, period_key
    if profile.parts:
        return composite_key(row, profile.parts)
    d = parse_time(row.get(profile.name), year_column=profile.grain == "year")
    return period_key(d, profile.bucket or profile.grain or "day") if d else None


def dates_of(rows: List[Dict[str, Any]], profile: Any) -> List[date]:
    """Each row's date (period start for numeric parts), skipping blanks.
    Empty for *_of_year periods, which have no year to place them in."""
    from .time_utils import parse_time
    if profile.parts:
        out = []
        for r in rows:
            k = composite_key(r, profile.parts)
            d = key_to_date(k, profile.grain) if k else None
            if d:
                out.append(d)
        return out
    return [d for d in (parse_time(r.get(profile.name), year_column=profile.grain == "year") for r in rows) if d]
