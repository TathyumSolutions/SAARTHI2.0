"""
A numeric calendar period (month = 7) is a time axis, not a measure, and a
rate/percentage is averaged, never summed.

Before: "monthly rejection rate by plant region and product category"
returned (region, category, month, rejection_rate); "month" was picked as the
measure and summed per region, charting "Month by Region" bars of ~300.
"""
import os
import sys
from decimal import Decimal

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services.databridge_services.agents.data_visualizer_agent import DataVisualizerAgent


def _viz():
    return DataVisualizerAgent()


def _rejection_rows():
    rows = []
    for region in ("North", "South", "West"):
        for category in ("Automotive", "Electrical"):
            for month in (7, 8, 9, 10, 11, 12):
                rows.append({
                    "region": region, "category": category, "month": Decimal(month),
                    "rejection_rate": Decimal("2.50") if region == "West" else Decimal("1.50"),
                })
    return rows


def test_numeric_month_is_the_time_axis_not_the_measure():
    cols = ["region", "category", "month", "rejection_rate"]
    cfg = _viz().generate_multiple_chart_configs(_rejection_rows(), cols)
    assert cfg["measure"] == "rejection_rate"
    assert cfg["recommended"] == "line"
    line = cfg["line"]
    assert line["data"]["labels"] == ["7", "8", "9", "10", "11", "12"]
    # Averaged across region/category rows, not summed: (2.5 + 1.5 + 1.5) / 3 * 2 rows each.
    assert line["data"]["datasets"][0]["data"] == [round((2.5 * 2 + 1.5 * 4) / 6, 4)] * 6


def test_integer_rate_column_still_beats_month():
    rows = [{"region": r, "month": m, "rejection_rate": 0} for r in ("N", "S") for m in (1, 2)]
    cfg = _viz().generate_multiple_chart_configs(rows, ["region", "month", "rejection_rate"])
    assert cfg["measure"] == "rejection_rate"


def test_year_and_month_numbers_form_ordered_periods():
    rows = [
        {"year": 2025, "month": 11, "rejection_rate": 1.0},
        {"year": 2025, "month": 12, "rejection_rate": 2.0},
        {"year": 2026, "month": 1, "rejection_rate": 3.0},
    ]
    cfg = _viz().generate_multiple_chart_configs(rows, ["year", "month", "rejection_rate"])
    assert cfg["line"]["data"]["labels"] == ["2025-11", "2025-12", "2026-01"]


def test_rate_by_category_is_averaged_and_never_a_pie():
    rows = [
        {"region": "North", "rejection_rate": 2.0},
        {"region": "North", "rejection_rate": 4.0},
        {"region": "South", "rejection_rate": 1.0},
    ]
    cfg = _viz().generate_multiple_chart_configs(rows, ["region", "rejection_rate"])
    assert cfg["bar"]["data"]["labels"] == ["North", "South"]
    assert cfg["bar"]["data"]["datasets"][0]["data"] == [3.0, 1.0]
    assert cfg["pie"] == {}


def test_totals_are_still_summed():
    rows = [{"region": "North", "total_sales": 10}, {"region": "North", "total_sales": 5}, {"region": "South", "total_sales": 1}]
    cfg = _viz().generate_multiple_chart_configs(rows, ["region", "total_sales"])
    assert cfg["bar"]["data"]["datasets"][0]["data"] == [15.0, 1.0]
