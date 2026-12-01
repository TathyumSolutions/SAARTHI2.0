"""
Column profiler - decides what each result column *is* before any chart is
chosen:

    time        a date/period column (gets a grain: day/week/month/quarter/year)
    measure     a number worth adding up or averaging (amount, count, rate)
    dimension   a label to group or filter by (region, category, branch name)
    identifier  a key that is unique per row (loan_id, document number)
    text        long free text (descriptions, remarks) - never charted

Measures also get a display format (currency / count / percent / number)
and how they combine across rows (sum, or avg for rates and averages -
adding up interest rates would be wrong).

The profile only ever holds column names and shapes - never cell values -
so it is safe to send next to an already PII-masked table.
"""
import re
from dataclasses import dataclass, asdict, field
from decimal import Decimal
from typing import Any, Dict, List, Optional

from .time_utils import (
    parse_time, detect_grain, bucket_grain, is_quarter_text,
)
from .period_parts import detect_period_part

ID_NAME = re.compile(
    r"(^id$|_id$|\bid\b|^id_|code$|_code$|number$|_no$|^no$|_num$|document|key$|_key$|uuid|guid|account$|_ref$|^ref_)",
    re.IGNORECASE,
)
TIME_NAME = re.compile(
    r"(date|_dt$|^dt_|timestamp|_at$|_on$|\bperiod\b|month|\byear\b|^year|year$|week|quarter|^day$|_day$)",
    re.IGNORECASE,
)
YEAR_NAME = re.compile(r"(\byear\b|^year|year$|_yr$|^yr_|fy$|^fy)", re.IGNORECASE)
# "number_of_loans" is a count, not an identifier.
COUNT_NAME = re.compile(r"(count|^num_|number_of|^no_of|qty|quantity|units|volume|_cnt$|^cnt_|^total_loans|how_many)", re.IGNORECASE)
AVG_NAME = re.compile(r"(rate|ratio|avg|average|mean|pct|percent|percentage|margin|yield|score|median|share|per_|_per|utili[sz]ation|ltv|dpd|tenure|age$|^age)", re.IGNORECASE)
PERCENT_NAME = re.compile(r"(pct|percent|percentage|ratio|share|rate|utili[sz]ation|_pc$|ltv)", re.IGNORECASE)
CURRENCY_NAME = re.compile(
    r"(amount|amt|revenue|price|cost|value|sales|balance|disburs|outstanding|principal|premium|emi|fee|"
    r"salary|income|profit|spend|budget|paid|payment|receivable|payable|exposure|limit|collection|"
    r"overdue|arrear|provision|charge|inr|usd|rupee|turnover|gmv|net_|gross_|interest_earned|loss)",
    re.IGNORECASE,
)
MIN_NAME = re.compile(r"(^min_|_min$|minimum|lowest|earliest)", re.IGNORECASE)
MAX_NAME = re.compile(r"(^max_|_max$|maximum|highest|latest|peak)", re.IGNORECASE)
MEASURE_HINT = re.compile(
    r"(amount|revenue|value|price|qty|quantity|total|sum|cost|sales|stock|weight|balance|count|rate|avg|"
    r"average|ratio|pct|percent|score|profit|margin|disburs|outstanding|emi|premium|fee|income|spend|loss|"
    r"number_of|volume)",
    re.IGNORECASE,
)
LONG_TEXT_CHARS = 60


@dataclass
class ColumnProfile:
    name: str
    label: str
    role: str                       # time | time_part | measure | dimension | identifier | text
    dtype: str                      # number | string | date | boolean
    distinct: int
    nulls: int
    format: str = "text"            # currency | count | percent | number | date | text
    aggregation: Optional[str] = None   # sum | avg | min | max (measures only)
    grain: Optional[str] = None         # time columns: grain of the data
    bucket: Optional[str] = None        # time columns: grain to chart at
    integer: bool = False
    percent_scale: Optional[int] = None  # 1 when 0-1 fractions, 100 when 0-100
    has_negative: bool = False
    part: Optional[str] = None          # numeric calendar part: year | month | quarter | week | yyyymm
    parts: Optional[Dict[str, str]] = None  # virtual period column: {part: source column}
    virtual: bool = False               # not a column of the rows (built from `parts`)
    mentioned_at: Optional[int] = None  # position the question names it (lower = earlier)
    extras: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("extras", None)
        data.pop("mentioned_at", None)
        return data


def pretty_label(name: str) -> str:
    text = re.sub(r"[_\s]+", " ", str(name or "")).strip()
    if not text:
        return ""
    words = []
    for w in text.split(" "):
        upper = w.upper()
        words.append(upper if upper in {"ID", "EMI", "NPA", "DPD", "LTV", "KYC", "GST", "INR", "USD", "SKU", "PO", "FY", "YTD", "MTD", "QTD"}
                     else w[:1].upper() + w[1:].lower())
    return " ".join(words)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


_NUMERIC_TEXT = re.compile(r"^\s*-?[\d,]*\.?\d+\s*$")


def to_number(v: Any) -> Optional[float]:
    if _is_number(v):
        return float(v)
    if isinstance(v, str) and _NUMERIC_TEXT.match(v):
        try:
            return float(v.replace(",", ""))
        except ValueError:
            return None
    return None


def profile_columns(rows: List[Dict[str, Any]], columns: Optional[List[str]] = None) -> List[ColumnProfile]:
    if columns is None:
        columns = []
        for row in rows:
            for key in row.keys():
                if key not in columns:
                    columns.append(key)
    n = len(rows)
    profiles: List[ColumnProfile] = []
    for col in columns:
        values = [row.get(col) for row in rows]
        non_null = [v for v in values if v is not None and not (isinstance(v, str) and not v.strip())]
        nulls = n - len(non_null)
        distinct = len({str(v) for v in non_null})
        profiles.append(_profile_one(col, non_null, distinct, nulls, n))
    return profiles


def _profile_one(col: str, non_null: List[Any], distinct: int, nulls: int, n: int) -> ColumnProfile:
    label = pretty_label(col)
    base = dict(name=col, label=label, distinct=distinct, nulls=nulls)

    if not non_null:
        return ColumnProfile(role="text", dtype="string", **base)

    if all(isinstance(v, bool) for v in non_null):
        return ColumnProfile(role="dimension", dtype="boolean", **base)

    numbers = [to_number(v) for v in non_null]
    all_numeric = all(x is not None for x in numbers)
    named_time = bool(TIME_NAME.search(col))
    named_year = bool(YEAR_NAME.search(col))

    # ---- time ----
    # Numeric "year" columns (2024, 2025) are time; other numbers never are.
    if not all_numeric or (named_year and all_numeric and all(1900 <= x <= 2200 and float(x).is_integer() for x in numbers)):
        dates = [parse_time(v, year_column=named_year) for v in non_null]
        parsed = [d for d in dates if d is not None]
        if parsed and len(parsed) == len(non_null) and (named_time or not all_numeric):
            grain = detect_grain(parsed, col, quarter_text=is_quarter_text(non_null))
            if named_year and all_numeric:
                return ColumnProfile(role="time", dtype="number", format="date", grain="year", bucket="year",
                                     part="year", integer=True, **base)
            return ColumnProfile(role="time", dtype="date", format="date", grain=grain,
                                 bucket=bucket_grain(grain, parsed), **base)

    # A number that names a calendar period (month = 7 from EXTRACT(MONTH ...),
    # quarter = 2, yyyymm = 202606) is a time axis - never a measure to sum.
    if all_numeric:
        part = detect_period_part(col, numbers)
        if part:
            return ColumnProfile(role="time_part", dtype="number", format="date", part=part, integer=True, **base)

    # ---- numbers ----
    if all_numeric:
        integer = all(float(x).is_integer() for x in numbers)
        has_negative = any(x < 0 for x in numbers)
        near_unique = n > 1 and distinct >= max(2, int(n * 0.9))
        id_named = bool(ID_NAME.search(col)) and not COUNT_NAME.search(col)
        hinted = bool(MEASURE_HINT.search(col)) or bool(COUNT_NAME.search(col))
        if id_named:
            return ColumnProfile(role="identifier", dtype="number", integer=integer, **base)
        if not hinted and integer and near_unique and not has_negative and n > 3:
            # A whole-number column with one value per row and no measure-ish
            # name reads as a key (sales document numbers), not a quantity.
            return ColumnProfile(role="identifier", dtype="number", integer=integer, **base)
        fmt, agg, scale = _measure_format(col, numbers, integer)
        return ColumnProfile(role="measure", dtype="number", format=fmt, aggregation=agg,
                             integer=integer, percent_scale=scale, has_negative=has_negative, **base)

    # ---- text ----
    avg_len = sum(len(str(v)) for v in non_null) / len(non_null)
    if avg_len > LONG_TEXT_CHARS:
        return ColumnProfile(role="text", dtype="string", **base)
    if ID_NAME.search(col) and distinct >= max(2, int(n * 0.9)):
        return ColumnProfile(role="identifier", dtype="string", **base)
    return ColumnProfile(role="dimension", dtype="string", **base)


def _measure_format(col: str, numbers: List[float], integer: bool):
    """(format, aggregation, percent_scale)"""
    if MIN_NAME.search(col):
        agg = "min"
    elif MAX_NAME.search(col):
        agg = "max"
    elif AVG_NAME.search(col) and not COUNT_NAME.search(col) and not re.search(r"(amount|total|sum)", col, re.I):
        agg = "avg"
    else:
        agg = "sum"

    if COUNT_NAME.search(col):
        return "count", agg, None
    if PERCENT_NAME.search(col) and not re.search(r"(amount|amt|price|value|sales|revenue)", col, re.I):
        lo, hi = min(numbers), max(numbers)
        if 0 <= lo and hi <= 1:
            return "percent", "avg" if agg == "sum" else agg, 1
        if 0 <= lo and hi <= 100:
            return "percent", "avg" if agg == "sum" else agg, 100
    if CURRENCY_NAME.search(col):
        return "currency", agg, None
    if integer and agg == "sum":
        return "count", agg, None
    return "number", agg, None


def mark_mentions(profiles: List[ColumnProfile], question: str) -> None:
    """Records where (if at all) the question names each column, so the
    views put first what the question asked about first. Matches the
    column's words ("product category" -> category, "branch region" ->
    region) and simple plurals."""
    q = (question or "").lower()
    if not q:
        return
    for p in profiles:
        words = [w for w in re.split(r"[_\s]+", p.name.lower()) if len(w) > 2 and w not in _STOP_WORDS]
        best = None
        for w in words:
            stem = w[:-1] if w.endswith("s") and len(w) > 4 else w
            m = re.search(r"\b" + re.escape(stem) + r"(s|es)?\b", q)
            if m and (best is None or m.start() < best):
                best = m.start()
        p.mentioned_at = best


_STOP_WORDS = {"total", "sum", "avg", "the", "and", "count", "number", "of", "per", "amount", "value", "name"}
