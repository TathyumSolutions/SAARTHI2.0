"""
Settings read from a user's free-text Query Instructions (Settings page),
for behaviour users can tune in plain words instead of a dedicated form.

Each setting only reads a sentence that talks about that setting, so an
unrelated number elsewhere in the instructions can't change it.
"""
import re

# Minimum similarity for a past LIKED question to count as a match for the
# self-learning feedback shown in Chain of Thought / Related Queries.
DEFAULT_MATCH_THRESHOLD = 0.80

_MATCH_WORDS = re.compile(r"\b(match|matches|matching|matched|similar|similarity|threshold|related quer(y|ies))\b", re.I)
_PERCENT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s*(%|percent\b)", re.I)
_FRACTION = re.compile(r"(?<![\d.])(0?\.\d+|1\.0+)(?![\d.%])")


def match_threshold_from_instructions(instructions: str, default: float = DEFAULT_MATCH_THRESHOLD) -> float:
    """e.g. "Query match threshold 90%" -> 0.90, "similarity threshold 0.85"
    -> 0.85. Falls back to `default` when no sentence about matching names
    a valid value (above 0, at most 100%)."""
    for sentence in re.split(r"[;\n]+|\.(?!\d)", instructions or ""):
        if not _MATCH_WORDS.search(sentence):
            continue
        percent = _PERCENT.search(sentence)
        if percent:
            value = float(percent.group(1)) / 100
        else:
            fraction = _FRACTION.search(sentence)
            if not fraction:
                continue
            value = float(fraction.group(1))
        if 0 < value <= 1:
            return value
    return default


# ---------------------------------------------------------------------------
# Relative date periods ("last 6 months", "past 30 days", "this year", ...)
# ---------------------------------------------------------------------------
# Demo and uploaded datasets are snapshots: their newest row is often months
# old, so "last 6 months" counted back from today's date returns nothing. By
# default every relative period is therefore anchored to the latest date
# actually present in the table's date column. This is the statement shown
# on the Settings page; it is applied in code whether or not the user has
# typed it.
RELATIVE_DATE_ANCHOR_INSTRUCTION = (
    "For relative periods such as \"last 6 months\", \"past 30 days\" or "
    "\"this year\", treat the most recent date in the table's date column as "
    "the current date, not today's date."
)

# Opt-out: a sentence about relative dates / the current date that asks for
# today's (system/calendar) date instead of the data's latest date.
_DATE_ANCHOR_WORDS = re.compile(
    r"\b(relative (date|period)s?|current date|last \d+|past \d+|date anchor)\b", re.I
)
_TODAY_WORDS = re.compile(r"\b(today'?s date|system date|calendar date|actual date|real date)\b", re.I)
_NEGATION = re.compile(r"\b(not|never|instead of|rather than)\b", re.I)


def relative_dates_use_today(instructions: str) -> bool:
    """True only when a sentence about relative dates explicitly asks for
    today's date (e.g. "Use today's date as the current date for relative
    periods"). A sentence that rejects today's date ("... not today's
    date") keeps the default data-anchored behaviour."""
    for sentence in re.split(r"[;\n]+|\.(?!\d)", instructions or ""):
        if not (_DATE_ANCHOR_WORDS.search(sentence) and _TODAY_WORDS.search(sentence)):
            continue
        today_pos = _TODAY_WORDS.search(sentence).start()
        if _NEGATION.search(sentence[:today_pos]):
            continue
        return True
    return False


def relative_date_rule(instructions: str = "") -> str:
    """Prompt rule for the planner / SQL generator describing how to turn a
    relative period into a filter, honouring the user's opt-out."""
    if relative_dates_use_today(instructions):
        return (
            "RELATIVE DATES: the user asked for relative periods (\"last 6 months\", "
            "\"past 30 days\", \"this year\") to count back from today's date - use "
            "CURRENT_DATE, e.g. orders.order_date >= CURRENT_DATE - INTERVAL '6 months'."
        )
    return (
        "RELATIVE DATES ANCHOR TO THE DATA, NOT TODAY: for relative periods such as "
        "\"last 6 months\", \"past 30 days\", \"last quarter\" or \"this year\", the "
        "current date is the MOST RECENT date in that table's date column - never "
        "CURRENT_DATE, NOW() or today's date. Compute it with a scalar subquery on "
        "the same table and column, e.g.\n"
        "  orders.order_date >= (SELECT MAX(order_date) FROM orders) - INTERVAL '6 months'\n"
        "  AND orders.order_date <= (SELECT MAX(order_date) FROM orders)\n"
        "For \"last N complete months\" leave out the latest month (it may be partial): "
        "orders.order_date >= DATE_TRUNC('month', (SELECT MAX(order_date) FROM orders)) "
        "- INTERVAL 'N months' AND orders.order_date < DATE_TRUNC('month', "
        "(SELECT MAX(order_date) FROM orders)). "
        "For \"this year\" use EXTRACT(YEAR FROM orders.order_date) = "
        "EXTRACT(YEAR FROM (SELECT MAX(order_date) FROM orders)). "
        "(orders/order_date are illustrative - use the real table and date column "
        "the question filters on.)"
    )
