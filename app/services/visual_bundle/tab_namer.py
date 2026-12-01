"""
Tab names, chart titles and the one-line question each view answers.

Tab names stay short and say *what* the view is ("Monthly trend · Region").
Titles and questions carry placeholders the frontend fills from the
current selection, so they stay true when the user switches measure or
Top-N:

    {measure}   label of the measure being shown ("Total Disbursed Amount")
    {top}       "Top 5 " when the view is cut to the top N, else ""
"""
from typing import Dict, Optional

_GRAIN_ADJ = {"day": "Daily", "week": "Weekly", "month": "Monthly", "quarter": "Quarterly", "year": "Yearly"}
_GRAIN_NOUN = {"day": "day", "week": "week", "month": "month", "quarter": "quarter", "year": "year"}


def _base(grain: Optional[str]) -> str:
    # "month_of_year" (month numbers with no year) reads as a month too.
    return (grain or "").replace("_of_year", "")


def grain_adjective(grain: Optional[str]) -> str:
    return _GRAIN_ADJ.get(_base(grain), "Trend")


def trend(grain: str, series_label: Optional[str]) -> Dict[str, str]:
    adj = grain_adjective(grain)
    noun = _GRAIN_NOUN.get(_base(grain), "period")
    if series_label:
        return {
            "tab": f"{adj} trend · {series_label}",
            "title": f"{{measure}} by {noun}, per {series_label}",
            "question": f"Is {{measure}} rising or falling for each {series_label}?",
        }
    return {
        "tab": f"{adj} trend",
        "title": f"{{measure}} by {noun}",
        "question": "Is {measure} rising or falling over time?",
    }


def time_heatmap(grain: str, dim_label: str) -> Dict[str, str]:
    noun = _GRAIN_NOUN.get(_base(grain), "period")
    return {
        "tab": f"{dim_label} × {noun.title()}",
        "title": f"{{measure}} by {dim_label} and {noun}",
        "question": f"Which {dim_label} moved, and in which {noun}?",
    }


def ranking(dim_label: str) -> Dict[str, str]:
    return {
        "tab": f"Ranking · {dim_label}",
        "title": f"{{top}}{dim_label} by {{measure}}",
        "question": f"Which {dim_label} leads on {{measure}}?",
    }


def breakdown(rows_label: str, cols_label: str) -> Dict[str, str]:
    return {
        "tab": f"{rows_label} × {cols_label}",
        "title": f"{{measure}} by {rows_label} and {cols_label}",
        "question": f"Where is {{measure}} concentrated across {rows_label} and {cols_label}?",
    }


def share(dim_label: str) -> Dict[str, str]:
    return {
        "tab": f"Share · {dim_label}",
        "title": f"Share of {{measure}} by {dim_label}",
        "question": f"What part of the total {{measure}} each {dim_label} contributes",
    }


def relationship(x_label: str, y_label: str, point_label: Optional[str]) -> Dict[str, str]:
    per = f" per {point_label}" if point_label else ""
    return {
        "tab": f"{x_label} vs {y_label}",
        "title": f"{x_label} vs {y_label}{per}",
        "question": (f"Do {point_label}s with more {x_label} also have more {y_label}?" if point_label
                     else f"Does {y_label} rise with {x_label}?"),
    }


def data_table() -> Dict[str, str]:
    return {
        "tab": "Data table",
        "title": "All rows",
        "question": "Every row behind the answer - sort, filter, or switch to Pivot for a cross-tab.",
    }
