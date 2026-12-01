"""
Period coverage - says plainly when the data doesn't span the periods the
question asked for ("last 6 complete months" but only 3 months came back),
or has holes in the middle of a time series. A chart that silently starts
three months late, or skips a month, reads as a trend that isn't there.
"""
from datetime import date
from typing import Any, Dict, List, Optional

from .column_profiler import ColumnProfile
from .question_intent import QuestionIntent
from .time_utils import (
    GRAINS, parse_time, period_key, period_label, periods_between, step_period, period_bounds,
)

# A first/last period missing more than this share of its days is called
# out as partial - a month with 5 days of data looks like a collapse.
PARTIAL_SHARE = 0.2

_GAP_GRAINS = ("week", "month", "quarter", "year")


def _ranges(keys: List[str], grain: str) -> List[str]:
    """['2026-09','2026-10','2026-11'] -> ['Sep 2026 – Nov 2026']"""
    out: List[List[str]] = []
    for k in sorted(keys):
        if out and step_period(out[-1][-1], grain) == k:
            out[-1].append(k)
        else:
            out.append([k])
    labels = []
    for run in out:
        first, last = period_label(run[0], grain), period_label(run[-1], grain)
        labels.append(first if len(run) == 1 else f"{first} – {last}")
    return labels


def _join(parts: List[str]) -> str:
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def check_coverage(rows: List[Dict[str, Any]], time_col: ColumnProfile, intent: QuestionIntent,
                   today: Optional[date] = None) -> Dict[str, Any]:
    today = today or date.today()
    year_col = time_col.grain == "year"
    dates = [d for d in (parse_time(r.get(time_col.name), year_column=year_col) for r in rows) if d]
    if not dates:
        return {"notes": []}

    notes: List[str] = []
    result: Dict[str, Any] = {}
    bucket = time_col.bucket or time_col.grain or "day"
    present = sorted({period_key(d, bucket) for d in dates})
    result["present"] = len(present)
    result["first"], result["last"] = present[0], present[-1]

    # 1. Fewer periods than the question asked for.
    req_n, req_grain = intent.requested_periods, intent.requested_grain
    if req_n and req_grain in GRAINS and GRAINS.index(req_grain) >= GRAINS.index(bucket if bucket in GRAINS else "day"):
        have = sorted({period_key(d, req_grain) for d in dates})
        # The window the question meant: the last N *complete* periods
        # before the current one.
        current = period_key(today, req_grain)
        window_end = step_period(current, req_grain, -1)
        window = periods_between(step_period(window_end, req_grain, -(req_n - 1)), window_end, req_grain)
        missing = [k for k in window if k not in set(have)]
        result.update({"requested": req_n, "requested_grain": req_grain, "covered": len(window) - len(missing)})
        if missing and len(have) < req_n:
            unit = req_grain + ("s" if req_n != 1 else "")
            span = _join(_ranges(have, req_grain)) if len(have) <= 3 else f"{period_label(have[0], req_grain)} – {period_label(have[-1], req_grain)}"
            notes.append(
                f"You asked for the last {req_n} {unit} ({period_label(window[0], req_grain)} – "
                f"{period_label(window[-1], req_grain)}), but the data only has {len(have)} "
                f"({span}). No rows for {_join(_ranges(missing, req_grain))}."
            )

    # 2. Holes inside the series.
    if bucket in _GAP_GRAINS and len(present) >= 2:
        expected = periods_between(present[0], present[-1], bucket)
        holes = [k for k in expected if k not in set(present)]
        if holes and len(expected) < 1000:
            result["gaps"] = holes
            shown = _ranges(holes, bucket)
            listed = _join(shown[:4]) + (f" and {len(shown) - 4} more" if len(shown) > 4 else "")
            notes.append(f"No data for {listed} - shown as a gap, not as zero.")

    # 3. Partial first / last period when daily data is charted by week/month/...
    if time_col.grain != bucket and bucket in GRAINS and len(present) >= 2:
        def fmt(d: date) -> str:
            return f"{d.day} {period_label(period_key(d, 'month'), 'month')}"
        last_start, last_end = period_bounds(present[-1], bucket)
        span = (last_end - last_start).days + 1
        latest = max(dates)
        if (last_end - latest).days > span * PARTIAL_SHARE:
            result["partial_last"] = present[-1]
            notes.append(f"{period_label(present[-1], bucket)} only has data up to {fmt(latest)}, "
                         f"so it will look lower than a full {bucket}.")
        first_start, first_end = period_bounds(present[0], bucket)
        earliest = min(dates)
        if (earliest - first_start).days > ((first_end - first_start).days + 1) * PARTIAL_SHARE:
            result["partial_first"] = present[0]
            notes.append(f"{period_label(present[0], bucket)} only has data from {fmt(earliest)}.")

    result["notes"] = notes
    return result
