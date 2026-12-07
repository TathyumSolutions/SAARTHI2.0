"""
Numeric fact check: every figure the answer states must be traceable to
the data the answer was built from - a value in the retrieved rows or
source text, a total the combiner computed, or a simple aggregate of a
result column (sum, average, min, max, count, a row's share of the
column total, or - for small tables - the difference / % change between
two rows). Deterministic, no LLM, a few milliseconds.

Understands Indian and Western notation: 1,23,456.78, ₹/Rs/INR/$, %,
K / thousand, lakh / lac, crore / cr, M / million, B / billion; and
accepts an answer figure that is the data value rounded to the precision
the answer wrote it with ("1.2 million" for 1,234,567).
"""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

_SCALES = {
    "k": 1e3, "thousand": 1e3,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5,
    "crore": 1e7, "crores": 1e7, "cr": 1e7,
    "m": 1e6, "mn": 1e6, "million": 1e6, "millions": 1e6,
    "b": 1e9, "bn": 1e9, "billion": 1e9, "billions": 1e9,
}
_NUMBER_RE = re.compile(
    r"(?<![\w.])(?P<sign>-)?(?:₹|rs\.?|inr|usd|\$|€|£)?\s?"
    r"(?P<int>\d{1,3}(?:,\d{2,3})+|\d+)(?P<dec>\.\d+)?"
    r"(?:\s?(?P<unit>%|percent\b|k\b|thousand\b|lakhs?\b|lacs?\b|crores?\b|cr\b|mn\b|millions?\b|m\b|bn\b|billions?\b|b\b))?"
    r"(?P<ord>st\b|nd\b|rd\b|th\b)?",
    re.I,
)
_YEAR_CONTEXT = re.compile(
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s*$|\b(fy|year|in|since|of|q[1-4])\s*'?$",
    re.I,
)
_LIST_MARKER = re.compile(r"(^|\n)\s*$")
_MAX_CANDIDATES = 50000
_PAIRWISE_MAX_ROWS = 20


class AnswerNumber:
    __slots__ = ("text", "value", "is_percent", "unit_size", "start", "end")

    def __init__(self, text, value, is_percent, unit_size, start, end):
        self.text, self.value, self.is_percent = text, value, is_percent
        self.unit_size, self.start, self.end = unit_size, start, end


def _parse(match: re.Match) -> Tuple[float, bool, float]:
    """(value, is_percent, rounding unit) for one regex match."""
    int_part = match.group("int").replace(",", "")
    dec = match.group("dec") or ""
    value = float(int_part + dec)
    unit = (match.group("unit") or "").lower()
    is_percent = unit in ("%", "percent")
    scale = 1.0 if is_percent or not unit else _SCALES.get(unit, 1.0)
    if dec:
        rounding = 10 ** -(len(dec) - 1)
    else:
        trailing = len(int_part) - len(int_part.rstrip("0")) if int_part.strip("0") else 0
        rounding = 10 ** trailing if value >= 1000 and not unit else 1.0
    if match.group("sign"):
        value = -value
    return value * scale, is_percent, rounding * scale


def numbers_in(text: str) -> List[AnswerNumber]:
    out = []
    for match in _NUMBER_RE.finditer(text or ""):
        try:
            value, is_percent, unit_size = _parse(match)
        except ValueError:
            continue
        out.append(AnswerNumber(match.group(0).strip(), value, is_percent, unit_size,
                                match.start(), match.end()))
    return out


def _raw_values(text: str) -> List[float]:
    """Every number written in a piece of source text (unscaled and scaled)."""
    values = []
    for match in _NUMBER_RE.finditer(text or ""):
        try:
            value, is_percent, _ = _parse(match)
        except ValueError:
            continue
        values.append(value)
        raw = float(match.group("int").replace(",", "") + (match.group("dec") or ""))
        if raw != abs(value):
            values.append(raw)
    return values


def _to_number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip().replace(",", "")
    text = re.sub(r"^(₹|rs\.?|inr|\$|usd)\s*", "", text, flags=re.I)
    try:
        number = float(text.rstrip("%"))
        return number if math.isfinite(number) else None
    except ValueError:
        return None


def build_candidates(table: Optional[List[Dict[str, Any]]], totals: Optional[Dict[str, Any]],
                     context_texts: Iterable[str]) -> Set[float]:
    candidates: Set[float] = set()
    rows = [r for r in (table or []) if isinstance(r, dict)]
    if rows:
        candidates.add(float(len(rows)))
    columns: Dict[str, List[float]] = {}
    for row in rows:
        for column, value in row.items():
            number = _to_number(value)
            if number is not None:
                candidates.add(number)
                columns.setdefault(column, []).append(number)
            elif value is not None:
                candidates.update(_raw_values(str(value)))
    for values in columns.values():
        total = sum(values)
        candidates.update({total, total / len(values), min(values), max(values), float(len(values))})
        if total:
            candidates.update(v / total * 100 for v in values)
        if len(values) <= _PAIRWISE_MAX_ROWS:
            for i, a in enumerate(values):
                for b in values[i + 1:]:
                    candidates.add(abs(a - b))
                    if b:
                        candidates.add((a - b) / abs(b) * 100)
                    if a:
                        candidates.add((b - a) / abs(a) * 100)
    for value in (totals or {}).values():
        number = _to_number(value)
        if number is not None:
            candidates.add(number)
    for text in context_texts:
        if text:
            candidates.update(_raw_values(text if isinstance(text, str) else json.dumps(text, default=str)))
        if len(candidates) > _MAX_CANDIDATES:
            break
    return {c for c in candidates if math.isfinite(c)}


def _matches(number: AnswerNumber, candidates: Set[float], tolerance_pct: float) -> bool:
    targets = [number.value]
    if number.is_percent:
        targets.append(number.value / 100.0)
    for target in targets:
        half_unit = number.unit_size / 2.0 if target == number.value else number.unit_size / 200.0
        for candidate in candidates:
            for c in (candidate, abs(candidate)):
                allowed = max(abs(c) * tolerance_pct / 100.0, half_unit, 1e-9)
                if abs(abs(target) - abs(c)) <= allowed:
                    return True
    return False


def _skippable(number: AnswerNumber, answer: str, question_values: List[float], ignore_upto: float) -> bool:
    raw = _NUMBER_RE.match(answer, number.start)
    if raw and raw.group("ord"):
        return True                                   # "3rd highest"
    if not number.is_percent and abs(number.value) <= ignore_upto and float(number.value).is_integer():
        return True                                   # small counts, list numbering
    if any(abs(number.value - q) < 1e-9 for q in question_values):
        return True                                   # echoed from the question
    is_plain_int = not number.is_percent and float(number.value).is_integer() and number.unit_size <= 1
    if is_plain_int and 1950 <= number.value <= 2100:
        before = answer[max(0, number.start - 14):number.start]
        if _YEAR_CONTEXT.search(before):
            return True                               # "March 2024", "FY 2025"
    after = answer[number.end:number.end + 1]
    if after == "." and _LIST_MARKER.search(answer[:number.start]):
        return True                                   # "1. Mumbai"
    return False


def check(answer: str, question: str, table: Optional[List[Dict[str, Any]]],
          totals: Optional[Dict[str, Any]], context_texts: Iterable[str],
          tolerance_pct: float = 1.0, ignore_small_integers_upto: float = 10) -> Dict[str, Any]:
    """Returns {"checked": n, "unverified": [figure text, ...], "applicable": bool}."""
    numbers = numbers_in(answer or "")
    question_values = [n.value for n in numbers_in(question or "")]
    to_check = [n for n in numbers if not _skippable(n, answer, question_values, ignore_small_integers_upto)]
    if not to_check:
        return {"applicable": True, "checked": 0, "unverified": []}
    candidates = build_candidates(table, totals, context_texts)
    if not candidates:
        return {"applicable": False, "checked": 0, "unverified": [n.text for n in to_check]}
    unverified = [n.text for n in to_check if not _matches(n, candidates, tolerance_pct)]
    return {"applicable": True, "checked": len(to_check), "unverified": unverified}


def stated_figures(answer: str, question: str, ignore_small_integers_upto: float = 10) -> List[str]:
    """Figures in the answer that are not trivial (used by the empty-result check)."""
    question_values = [n.value for n in numbers_in(question or "")]
    return [n.text for n in numbers_in(answer or "")
            if not _skippable(n, answer or "", question_values, ignore_small_integers_upto)]
