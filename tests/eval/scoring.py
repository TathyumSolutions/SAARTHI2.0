"""Score one Saarthi answer against a catalogue question.

An answer is checked five ways, each only when the question asks for it:

  route     every expected source type (Database, Spreadsheet, Files, API)
            appears in the answer's sources
  numbers   share of the reference numbers found in the answer text or table
  text      share of the reference names / codes found (agent codes, POs ...)
  facts     every required fact from the documents or the card is stated
  refusal   for "should refuse" questions: the answer says the data is
            missing, and gives no table of figures

Caveats (the warnings a careful answer adds) are reported but not scored,
because they are worded in too many ways to check reliably.

The score is the average of the content checks (numbers, text, facts,
refusal). Verdict: PASS when every check passes, route included (numbers
and text at 90% or more); PARTIAL when the score is at least 50%, or when
only numbers under an ambiguous definition are missed; FAIL otherwise; ERROR when Saarthi
returned no answer; SKIPPED when the question has no expected answer yet.
"""
from __future__ import annotations

import bisect
import math
import re
from dataclasses import dataclass, field

PASS_RATIO = 0.9

# Number in text: 1,23,456.78 / 12.5 / -3 ; optional scale word after it.
_NUM = re.compile(
    r"(?<![\w.])(?P<neg>[-−])?(?P<num>\d[\d,]*(?:\.\d+)?)"
    r"(?:\s*(?P<scale>crores?|cr\b|lakhs?|lacs?|l\b|k\b|thousand|millions?|mn\b|billions?|bn\b))?",
    re.IGNORECASE,
)
_SCALE = {
    "crore": 1e7, "crores": 1e7, "cr": 1e7,
    "lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5,
    "k": 1e3, "thousand": 1e3,
    "million": 1e6, "millions": 1e6, "mn": 1e6,
    "billion": 1e9, "billions": 1e9, "bn": 1e9,
}

REFUSAL = re.compile(
    r"not available|isn.t available|unavailable|not present|"
    r"(does|do)(n.t| not) (contain|have|include|record|store|track|capture|hold|provide|specify|state)|"
    r"no (data|column|field|record|information|history|details?)\b|"
    r"not (recorded|captured|tracked|stored|possible|provided|included|specified)|"
    r"cannot (be )?(determined|answered|calculated|computed|identified|determine|answer|calculate|compute|identify|confirm)|"
    r"can.t (determine|answer|calculate|compute|identify|confirm)|unable to|missing|insufficient|not enough",
    re.IGNORECASE,
)

SOURCE_TAG = re.compile(r"<\s*(Database|Spreadsheet|Files|API|General)\s*>", re.IGNORECASE)
ROUTER_TRACK = {"DB": "Database", "DATABASE": "Database", "SPREADSHEET": "Spreadsheet",
                "FILES": "Files", "RAG": "Files", "API": "API", "GENERAL": "General"}


@dataclass
class Candidate:
    value: float
    tol: float  # half a unit of the precision it was written with


def numbers_in_text(text: str) -> list[Candidate]:
    out = []
    for m in _NUM.finditer(text or ""):
        raw = m.group("num").replace(",", "")
        try:
            v = float(raw)
        except ValueError:
            continue
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        scale = _SCALE.get((m.group("scale") or "").lower(), 1.0)
        sign = -1.0 if m.group("neg") else 1.0
        out.append(Candidate(sign * v * scale, 0.5 * 10 ** -decimals * scale))
        if m.group("neg"):  # "2026-08-22": the dash is a separator, not a sign
            out.append(Candidate(v * scale, 0.5 * 10 ** -decimals * scale))
    return out


def _cells(table) -> list:
    if isinstance(table, dict):
        table = table.get("rows") or table.get("data") or []
    cells = []
    for row in table or []:
        if isinstance(row, dict):
            cells.extend(row.values())
        elif isinstance(row, (list, tuple)):
            cells.extend(row)
        else:
            cells.append(row)
    return cells


@dataclass
class AnswerView:
    """What the scorer reads from one Saarthi response."""
    text: str                       # answer + insights + every table cell, for text checks
    answer: str                     # the answer text alone
    table_rows: int
    table_values: list = field(default_factory=list)   # sorted exact numbers from table cells
    text_numbers: list = field(default_factory=list)   # Candidates from written text
    sources: set = field(default_factory=set)
    error: str | None = None

    @classmethod
    def from_response(cls, resp: dict | None, error: str | None = None) -> "AnswerView":
        resp = resp or {}
        answer = resp.get("answer") or ""
        if not isinstance(answer, str):
            answer = str(answer)
        insights = resp.get("insights") or []
        insight_text = " ".join(str(i) for i in insights) if isinstance(insights, list) else str(insights)
        tables = [resp.get("table") or []]
        cells = []
        for t in tables:
            cells.extend(_cells(t))
        values, strings = [], []
        for c in cells:
            if isinstance(c, bool) or c is None:
                continue
            if isinstance(c, (int, float)) and math.isfinite(c):
                values.append(float(c))
            else:
                strings.append(str(c))
        text_numbers = numbers_in_text(answer) + numbers_in_text(insight_text)
        for s in strings:  # numbers written as text in cells ("1,234.50", "12.3%")
            text_numbers.extend(numbers_in_text(s))
        totals = resp.get("totals") or {}
        if isinstance(totals, dict):
            for v in totals.values():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    values.append(float(v))
        sources = set()
        for s in resp.get("sources") or []:
            m = SOURCE_TAG.search(str(s))
            if m:
                sources.add(m.group(1).title() if m.group(1).upper() != "API" else "API")
        decision = str(resp.get("router_decision") or "").upper()
        if decision in ROUTER_TRACK:
            sources.add(ROUTER_TRACK[decision])
        table = resp.get("table") or []
        return cls(
            text=" ".join([answer, insight_text] + strings),
            answer=answer,
            table_rows=len(table) if isinstance(table, list) else 0,
            table_values=sorted(values),
            text_numbers=text_numbers,
            sources=sources,
            error=error or (resp.get("error") if isinstance(resp.get("error"), str) else None),
        )

    def has_number(self, expected: float) -> bool:
        """True if the answer shows `expected`, allowing for rounding and for
        a percentage written as a fraction or the other way round."""
        for target in (expected, expected / 100.0, expected * 100.0):
            # Table cells are exact: allow 2-decimal rounding only, scaled
            # with the percent conversion.
            tol = max(abs(target) * 1e-9, 0.0051 * abs(target / expected))
            i = bisect.bisect_left(self.table_values, target - tol)
            if i < len(self.table_values) and self.table_values[i] <= target + tol:
                return True
            for c in self.text_numbers:
                if abs(c.value - target) <= max(c.tol * 1.001, abs(target) * 1e-9):
                    return True
        return False


def expected_numbers(ref_result: dict, keys: list[str]) -> list[float]:
    cols = ref_result["columns"]
    idx = [cols.index(k) for k in keys if k in cols]
    out = []
    for row in ref_result["rows"]:
        for i in idx:
            v = row[i]
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v != 0:
                out.append(float(v))
    return out


def expected_texts(ref_result: dict, keys: list[str]) -> list[str]:
    cols = ref_result["columns"]
    idx = [cols.index(k) for k in keys if k in cols]
    return [str(row[i]) for row in ref_result["rows"] for i in idx if row[i] not in (None, "")]


def _regex_all(patterns, text) -> bool:
    return all(re.search(p, text, re.IGNORECASE) for p in patterns)


def _regex_any(patterns, text) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def check_rule(rule: dict, text: str) -> bool:
    ok = True
    if rule.get("all_of"):
        ok &= _regex_all(rule["all_of"], text)
    if rule.get("any_of"):
        ok &= _regex_any(rule["any_of"], text)
    if rule.get("none_of"):
        ok &= not _regex_any(rule["none_of"], text)
    return ok


@dataclass
class Score:
    qid: str
    verdict: str
    score: float | None = None
    route_ok: bool | None = None
    sources_found: list = field(default_factory=list)
    numbers: float | None = None
    numbers_found: int = 0
    numbers_expected: int = 0
    text: float | None = None
    facts: float | None = None
    facts_missed: list = field(default_factory=list)
    refusal_ok: bool | None = None
    caveats_found: list = field(default_factory=list)
    caveats_missed: list = field(default_factory=list)
    notes: list = field(default_factory=list)


def _ratio(found, total):
    return None if total == 0 else found / total


def score_question(q: dict, expected: dict | None, view: AnswerView) -> Score:
    qid = q["id"]
    if q.get("scorable") is False:
        return Score(qid, "SKIPPED", notes=["no expected answer yet"])
    if view.error or not (view.answer or view.table_rows):
        return Score(qid, "ERROR", notes=[view.error or "empty answer"])

    s = Score(qid, "FAIL", sources_found=sorted(view.sources))
    parts = []

    want = set(q.get("expect_sources") or [])
    if want:
        s.route_ok = want <= view.sources
        if not s.route_ok:
            s.notes.append("missing source: " + ", ".join(sorted(want - view.sources)))

    # Numbers and names, per reference. Primary references are averaged;
    # an alternative presentation counts if it scores better.
    prim, alts, dd_missed = [], [], False
    text_found = text_total = 0
    for ref in q.get("reference") or []:
        if ref.get("role") == "info":
            continue
        res = (expected or {}).get(ref["name"])
        if res is None:
            s.notes.append(f"no expected result for {ref['name']} - run build_expected")
            continue
        nums = expected_numbers(res, ref.get("keys") or [])
        found = sum(1 for v in nums if view.has_number(v))
        ratio = _ratio(found, len(nums))
        if ratio is not None:
            (alts if ref.get("role") == "alternative" else prim).append((ratio, found, len(nums), ref))
        if ref.get("role") != "alternative":
            texts = expected_texts(res, ref.get("text_keys") or [])
            low = view.text.lower()
            text_found += sum(1 for t in texts if t.lower() in low)
            text_total += len(texts)
    if prim or alts:
        best = None
        if prim:
            best = (sum(p[0] for p in prim) / len(prim), sum(p[1] for p in prim), sum(p[2] for p in prim), prim)
        for a in alts:
            if best is None or a[0] > best[0]:
                best = (a[0], a[1], a[2], [a])
        s.numbers, s.numbers_found, s.numbers_expected = best[0], best[1], best[2]
        parts.append(s.numbers)
        dd_missed = s.numbers < PASS_RATIO and all(p[3].get("definition_dependent") for p in best[3])
    s.text = _ratio(text_found, text_total)
    if s.text is not None:
        parts.append(s.text)

    facts = q.get("facts") or []
    if facts:
        ok = [f for f in facts if check_rule(f, view.text)]
        s.facts = len(ok) / len(facts)
        s.facts_missed = [f["label"] for f in facts if f not in ok]
        parts.append(s.facts)

    if q.get("expect_refusal"):
        said_missing = bool(REFUSAL.search(view.text))
        s.refusal_ok = said_missing and view.table_rows == 0
        if said_missing and view.table_rows:
            s.notes.append("said data is missing but still returned a table")
        parts.append(1.0 if s.refusal_ok else 0.0)

    for c in q.get("caveats") or []:
        (s.caveats_found if check_rule(c, view.text) else s.caveats_missed).append(c["label"])

    # The score is the answer's content; choosing the right sources is a
    # condition for PASS, not part of the score.
    if parts:
        s.score = round(sum(parts) / len(parts), 3)
    elif s.route_ok is not None:
        s.score = 1.0 if s.route_ok else 0.0
    passed = (
        s.route_ok in (None, True)
        and (s.numbers is None or s.numbers >= PASS_RATIO)
        and (s.text is None or s.text >= PASS_RATIO)
        and (s.facts is None or s.facts == 1.0)
        and s.refusal_ok in (None, True)
    )
    if passed:
        s.verdict = "PASS"
    elif (s.score or 0) >= 0.5:
        s.verdict = "PARTIAL"
    elif dd_missed and s.route_ok is not False:
        s.verdict = "PARTIAL"
        s.notes.append("numbers differ, but the question is ambiguous - check the definition used")
    return s
