"""
View recommender - lists every view the result's *shape* supports, scores
each against the question's wording, and keeps the best few as tabs.

Shape -> candidate views
    time + measure                    Trend (line; grouped bars for <= 4 periods),
                                      coloured by the smallest dimension (<= 8 values)
    time + a many-valued dimension    Dimension × period heatmap
    dimension + measure               Ranking (horizontal bars, top N)
    two dimensions                    Breakdown heatmap (or stacked bars when one
                                      side has only 2 values)
    dimension with 2-6 values         Share (donut) - additive measures only
    two or more measures              Relationship (scatter), one point per label
    always                            Data table (with pivot)

Two measures with different units never share an axis: every chart shows
one measure at a time and the pane offers a toggle.
"""
from typing import Any, Dict, List, Optional

from . import tab_namer
from .column_profiler import ColumnProfile, MEASURE_HINT
from .question_intent import QuestionIntent

MAX_CHART_TABS = 4
MAX_COLOR_SERIES = 8      # categorical palette size; more folds into "Others"
MAX_SHARE_SLICES = 6
MIN_SCATTER_POINTS = 5

RECORDS_MEASURE = "__records__"


def records_measure() -> ColumnProfile:
    """Row count, offered only when the result has no measure of its own
    but does have a repeated label to count by (a list of loans -> loans
    per status)."""
    return ColumnProfile(name=RECORDS_MEASURE, label="Records", role="measure", dtype="number",
                         distinct=0, nulls=0, format="count", aggregation="count", integer=True)


def _mention_key(p: ColumnProfile):
    return (p.mentioned_at is None, p.mentioned_at if p.mentioned_at is not None else 0)


def order_measures(measures: List[ColumnProfile], preferred: Optional[str]) -> List[ColumnProfile]:
    def key(p: ColumnProfile):
        return (
            0 if preferred and p.name == preferred else 1,
            _mention_key(p),
            0 if MEASURE_HINT.search(p.name) else 1,
            0 if p.aggregation == "sum" else 1,
        )
    return sorted(measures, key=key)


def order_dimensions(dims: List[ColumnProfile]) -> List[ColumnProfile]:
    """Dimensions the question names come first, in the order it names
    them; the rest by how readable they are to group by (fewer values)."""
    return sorted(dims, key=lambda p: (_mention_key(p), p.distinct))


def recommend_views(
    profiles: List[ColumnProfile],
    intent: QuestionIntent,
    period_count: int = 0,
    row_count: int = 0,
) -> Dict[str, Any]:
    by_role: Dict[str, List[ColumnProfile]] = {}
    for p in profiles:
        by_role.setdefault(p.role, []).append(p)

    times = by_role.get("time", [])
    time = times[0] if times else None
    measures = by_role.get("measure", [])
    dims = [d for d in by_role.get("dimension", []) if d.distinct >= 2]
    # Identifiers are labels of last resort (branch_id with an amount).
    if not dims:
        dims = [i for i in by_role.get("identifier", []) if 2 <= i.distinct <= 500]
    dims = order_dimensions(dims)

    views: List[Dict[str, Any]] = []
    if not measures:
        repeated = [d for d in dims if d.distinct < max(2, row_count) and d.distinct <= 50]
        if not repeated and not (time and period_count >= 2):
            return {"views": [], "dimensions": dims, "time": time}
        measures = [records_measure()]
        # Counting rows by a label that is (nearly) unique per row gives a
        # bar of 1 for every row - only repeated labels are worth counting.
        dims = repeated

    measure = measures[0]
    additive = measure.aggregation in ("sum", "count") and not measure.has_negative
    primary = dims[0] if dims else None

    # ---- Trend ----
    if time and period_count >= 2:
        small = [d for d in dims if d.distinct <= MAX_COLOR_SERIES]
        series = small[0] if small else (primary if primary else None)
        text = tab_namer.trend(time.bucket or time.grain, series.label if series else None)
        views.append(_view(
            "trend", "trend", "line" if period_count > 4 else "bar",
            score=70 + (35 if intent.trend else 0) + (10 if series is not None and series.mentioned_at is not None else 0),
            text=text, x=time.name, series=series.name if series else None,
        ))
        # A dimension with too many values to colour becomes a period heatmap.
        wide = [d for d in dims if d.distinct > MAX_COLOR_SERIES]
        if wide:
            d = wide[0]
            views.append(_view(
                f"time-heatmap-{d.name}", "breakdown", "heatmap",
                score=50 + (10 if d.mentioned_at is not None else 0),
                text=tab_namer.time_heatmap(time.bucket or time.grain, d.label),
                rows=d.name, cols=time.name,
            ))

    # ---- Breakdown of two dimensions ----
    if len(dims) >= 2:
        a, b = dims[0], dims[1]
        bigger, smaller = (a, b) if a.distinct >= b.distinct else (b, a)
        both_named = a.mentioned_at is not None and b.mentioned_at is not None
        if smaller.distinct >= 3:
            views.append(_view(
                f"breakdown-{bigger.name}-{smaller.name}", "breakdown", "heatmap",
                score=60 + (25 if both_named or intent.compare else 0),
                text=tab_namer.breakdown(bigger.label, smaller.label),
                rows=bigger.name, cols=smaller.name,
            ))
        else:
            views.append(_view(
                f"breakdown-{bigger.name}-{smaller.name}", "breakdown", "stacked_bar",
                score=58 + (25 if both_named or intent.compare else 0),
                text=tab_namer.breakdown(bigger.label, smaller.label),
                x=bigger.name, series=smaller.name,
            ))

    # ---- Ranking ----
    for i, d in enumerate(dims[:2]):
        views.append(_view(
            f"ranking-{d.name}", "ranking", "hbar",
            score=(65 if i == 0 else 45) + (25 if intent.rank and i == 0 else 0)
            + (8 if d.mentioned_at is not None else 0),
            text=tab_namer.ranking(d.label), x=d.name,
        ))

    # ---- Share ----
    share_dims = [d for d in dims if 2 <= d.distinct <= MAX_SHARE_SLICES]
    if share_dims and additive:
        d = share_dims[0]
        views.append(_view(
            f"share-{d.name}", "share", "donut",
            score=35 + (45 if intent.share else 0) + (5 if d.mentioned_at is not None else 0),
            text=tab_namer.share(d.label), x=d.name,
        ))

    # ---- Relationship between two measures ----
    real_measures = [m for m in measures if m.name != RECORDS_MEASURE]
    if len(real_measures) >= 2:
        label_dim = next((d for d in dims if d.distinct >= MIN_SCATTER_POINTS), None)
        if label_dim is not None or (not dims and row_count >= MIN_SCATTER_POINTS):
            mx, my = real_measures[0], real_measures[1]
            views.append(_view(
                f"relationship-{mx.name}-{my.name}", "relationship", "scatter",
                score=30 + (45 if intent.relation else 0),
                text=tab_namer.relationship(mx.label, my.label, label_dim.label if label_dim else None),
                x_measure=mx.name, y_measure=my.name, label=label_dim.name if label_dim else None,
                measure_mode="fixed",
            ))

    views.sort(key=lambda v: -v["score"])
    seen, chart_views = set(), []
    for v in views:
        if v["id"] in seen:
            continue
        seen.add(v["id"])
        chart_views.append(v)
    chart_views = chart_views[:MAX_CHART_TABS]

    pivot_rows = [d.name for d in dims[:2]]
    data_view = _view("data", "data", "table", score=0, text=tab_namer.data_table(),
                      pivot={"rows": pivot_rows, "cols": time.name if time else None})
    return {"views": chart_views + [data_view], "measures": measures, "dimensions": dims, "time": time}


def _view(view_id: str, kind: str, chart: str, score: float, text: Dict[str, str], **enc) -> Dict[str, Any]:
    view = {"id": view_id, "kind": kind, "chart": chart, "score": score,
            "tab": text["tab"], "title": text["title"], "question": text["question"],
            "measure_mode": enc.pop("measure_mode", "selectable")}
    view.update({k: v for k, v in enc.items() if v is not None})
    return view
