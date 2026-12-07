"""
Attaches a visual bundle to a finished answer (chat, API v1).

Every track (database, spreadsheet, reused query, multi-source merge)
reaches the user through the same response dict, so building the bundle
here - from the final `table`, after guardrail masking - means every
answer gets the same interactive pane, and the pane always describes
exactly the rows the user sees and downloads.

A bundle the pipeline already built (e.g. the visualizer agent, which knows
the measure a merged answer computed) is kept when it still matches the
table's columns.
"""
from typing import Any, Dict, Optional

from app.utils.instruction_settings import relative_dates_use_today

from .bundle_builder import build_visual_bundle


def _table_columns(table) -> list:
    cols: list = []
    for row in table:
        if isinstance(row, dict):
            for k in row.keys():
                if k not in cols:
                    cols.append(k)
    return cols


def _top_n_from_instructions(system_instructions: str) -> Optional[int]:
    if not system_instructions:
        return None
    try:
        from app.services.databridge_services.agents.data_visualizer_agent import DataVisualizerAgent
        return DataVisualizerAgent.chart_top_n_from_instructions(system_instructions)
    except Exception:
        return None


def attach_visual_bundle(response: Any, question: str = "", system_instructions: str = "") -> Any:
    if not isinstance(response, dict):
        return response
    table = response.get("table")
    chart = response.get("chart")
    if not isinstance(chart, dict):
        chart = {}

    if not isinstance(table, list) or len(table) < 2 or response.get("error"):
        if chart.get("bundle"):
            chart = dict(chart)
            chart.pop("bundle", None)
            response["chart"] = chart
        return response

    columns = _table_columns(table)
    existing = chart.get("bundle")
    if isinstance(existing, dict) and existing.get("row_count") == len(table) and \
            {c["name"] for c in existing.get("columns", [])
             if not c.get("virtual") and c.get("name") != "__records__"} == set(columns):
        return response

    preferred = existing.get("default_measure") if isinstance(existing, dict) else None
    try:
        bundle = build_visual_bundle(
            table, columns, question=question,
            top_n=_top_n_from_instructions(system_instructions),
            preferred_measure=preferred if preferred in columns else None,
            anchor_today=relative_dates_use_today(system_instructions or ""),
        )
    except Exception as exc:  # a pane is a nice-to-have; never fail the answer
        print(f"⚠️ [VisualBundle] Could not build visual bundle: {exc}")
        bundle = None

    chart = dict(chart)
    if bundle:
        chart["bundle"] = bundle
    else:
        chart.pop("bundle", None)
    response["chart"] = chart
    return response
