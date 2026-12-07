"""
Question intent - what kind of view the question is asking for, read from
its wording. Used only to *rank* the views the data supports; it never
invents a view the data can't back.
"""
import re
from dataclasses import dataclass
from typing import Optional

_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
    "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "eighteen": 18, "twenty": 20,
    "twenty-four": 24, "thirty": 30, "thirty-six": 36,
}

TREND = re.compile(
    r"\b(trend|trends|trending|over time|monthly|month[- ]on[- ]month|month[- ]wise|by month|per month|each month|"
    r"weekly|by week|per week|daily|by day|per day|quarterly|by quarter|yearly|annual|by year|per year|"
    r"year[- ]on[- ]year|yoy|mom|growth|grew|growing|declin\w*|movement|time series|over the (last|past)|"
    r"(last|past|previous|trailing) \w+ (days?|weeks?|months?|quarters?|years?))\b",
    re.IGNORECASE,
)
SHARE = re.compile(
    r"\b(share|proportion|percentage of|% of|percent of|contribution|contribute|composition|mix|split|"
    r"distribution|breakup|break-up)\b",
    re.IGNORECASE,
)
RANK = re.compile(
    r"\b(top|bottom|highest|lowest|most|least|best|worst|largest|smallest|biggest|leading|rank|ranking|ranked|maximum|minimum)\b",
    re.IGNORECASE,
)
COMPARE = re.compile(r"\b(compare|comparison|versus|vs\.?|against|by .+ and .+|across .+ and .+)\b", re.IGNORECASE)
RELATION = re.compile(r"\b(correlat\w*|relationship|related to|depend\w* on|impact of|effect of)\b", re.IGNORECASE)
PERIOD = re.compile(
    r"\b(last|past|previous|trailing|recent)\s+(\d{1,3}|" + "|".join(sorted(_NUMBER_WORDS, key=len, reverse=True)) +
    r")\s+(?:complete\s+|full\s+|calendar\s+)?(day|week|month|quarter|year)s?\b",
    re.IGNORECASE,
)


@dataclass
class QuestionIntent:
    trend: bool = False
    share: bool = False
    rank: bool = False
    compare: bool = False
    relation: bool = False
    requested_periods: Optional[int] = None
    requested_grain: Optional[str] = None


def read_intent(question: str) -> QuestionIntent:
    q = question or ""
    intent = QuestionIntent(
        trend=bool(TREND.search(q)),
        share=bool(SHARE.search(q)),
        rank=bool(RANK.search(q)),
        compare=bool(COMPARE.search(q)),
        relation=bool(RELATION.search(q)),
    )
    m = PERIOD.search(q)
    if m:
        raw = m.group(2).lower()
        intent.requested_periods = int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw)
        intent.requested_grain = m.group(3).lower()
    return intent
