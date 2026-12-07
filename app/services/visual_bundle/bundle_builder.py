"""
Visual bundle builder - turns a result table into a *description* of an
interactive visual pane:

    columns      what each column is (time / measure / dimension / ...) and how
                 to format it
    filters      one slicer per dimension, plus a period range for time
    measures     the figures the pane can switch between
    views        2-5 ranked tabs, each a chart spec with a plain-words name
    notes        coverage warnings ("asked for 6 months, data has 3")

The bundle never holds cell values. The frontend reads the rows from the
answer's own `table` - the same rows the user sees and downloads, after
guardrail masking - and does all grouping and filtering itself, so
clicking a filter needs no new query or LLM call.

Format version: BUNDLE_VERSION. Documented for API consumers in
API_DOCUMENTATION.md ("Visual bundle").
"""
from datetime import date
from typing import Any, Dict, List, Optional

from .column_profiler import profile_columns, mark_mentions
from .coverage import check_coverage
from .question_intent import read_intent
from .period_parts import combine_parts, period_of, dates_of
from .view_recommender import recommend_views, order_measures, MAX_COLOR_SERIES

BUNDLE_VERSION = 1
DEFAULT_TOP_N = 5
# Above this many rows the browser still copes, but slicers and redraws
# slow down - the pane says so.
CLIENT_ROW_SOFT_LIMIT = 20000
SEARCHABLE_FILTER_VALUES = 12


def build_visual_bundle(
    rows: List[Dict[str, Any]],
    columns: Optional[List[str]] = None,
    question: str = "",
    top_n: Optional[int] = None,
    preferred_measure: Optional[str] = None,
    today: Optional[date] = None,
    anchor_today: bool = False,
) -> Optional[Dict[str, Any]]:
    """The bundle for `rows`, or None when there's nothing to visualise
    (fewer than 2 rows, or a lookup with nothing to measure or count)."""
    rows = [r for r in (rows or []) if isinstance(r, dict)]
    if len(rows) < 2:
        return None

    profiles = profile_columns(rows, columns)
    mark_mentions(profiles, question)
    # Numeric year + month (EXTRACT(...)) or yyyymm become one period column.
    virtual_period = combine_parts(profiles)
    if virtual_period is not None:
        profiles.append(virtual_period)
    intent = read_intent(question)

    time_profile = next((p for p in profiles if p.role == "time"), None)
    period_count = 0
    coverage: Dict[str, Any] = {"notes": []}
    if time_profile:
        period_count = len({k for k in (period_of(r, time_profile) for r in rows) if k})
        coverage = check_coverage(dates_of(rows, time_profile), time_profile, intent, today=today,
                                  anchor_today=anchor_today)

    rec = recommend_views(profiles, intent, period_count=period_count, row_count=len(rows))
    chart_views = [v for v in rec["views"] if v["kind"] != "data"]
    if not chart_views:
        return None

    measures = order_measures(rec["measures"], preferred_measure)
    dims = rec["dimensions"]

    filters: List[Dict[str, Any]] = []
    if time_profile and period_count >= 2:
        filters.append({"column": time_profile.name, "label": time_profile.label, "type": "period_range",
                        "grain": time_profile.bucket or time_profile.grain})
    for d in dims:
        filters.append({"column": d.name, "label": d.label, "type": "values",
                        "searchable": d.distinct > SEARCHABLE_FILTER_VALUES})

    notes = list(coverage.get("notes") or [])
    if len(rows) > CLIENT_ROW_SOFT_LIMIT:
        notes.append(f"{len(rows):,} rows - filters may take a moment to apply.")

    # Few rows read best as the table itself; the charts stay one click away.
    default_view = "data" if len(rows) <= 3 else chart_views[0]["id"]

    # The virtual "Records" count measure is described like a column too.
    column_dicts = [p.to_dict() for p in profiles] + \
        [m.to_dict() for m in measures if m.name == "__records__"]

    return {
        "version": BUNDLE_VERSION,
        "row_count": len(rows),
        "columns": column_dicts,
        "time": time_profile.name if time_profile else None,
        "measures": [m.name for m in measures],
        "default_measure": measures[0].name,
        "dimensions": [d.name for d in dims],
        "filters": filters,
        "views": [{k: v for k, v in view.items() if k != "score"} for view in rec["views"]],
        "default_view": default_view,
        "top_n": top_n or DEFAULT_TOP_N,
        "max_series": MAX_COLOR_SERIES,
        "coverage": {k: v for k, v in coverage.items() if k != "notes"},
        "notes": notes,
    }


def describe_bundle(bundle: Optional[Dict[str, Any]]) -> str:
    """One line for the Chain of Thought: which tabs were built."""
    if not bundle:
        return ""
    tabs = [v["tab"] for v in bundle.get("views", [])]
    return f"Built {len(tabs)} view{'s' if len(tabs) != 1 else ''}: " + ", ".join(tabs) + "."
