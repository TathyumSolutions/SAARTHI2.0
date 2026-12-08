"""SQL rules: well-formed, single read-only statement, must / must-not
clauses, tables used, date filter when a period is asked, runs without
error, result-set match by value, row count and empty result.

The result-set match reuses the regression framework's value comparison
(regression/evaluator.py): columns are matched by their values, not their
names; numbers within a tolerance; % and fractions interchangeable."""
from __future__ import annotations

import re

from . import as_list, as_text, rule
from .sets import norm_name

_FENCE = re.compile(r"^\s*```(?:sql)?\s*|\s*```\s*$", re.I)
_WRITE = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|GRANT|REVOKE|CREATE|EXEC|EXECUTE|CALL|MERGE|COPY|VACUUM)\b", re.I)
_TABLE_REF = re.compile(r"\b(?:FROM|JOIN)\s+((?:\"?[a-zA-Z_][\w$]*\"?\.)?\"?[a-zA-Z_][\w$]*\"?)", re.I)
_PERIOD_WORDS = re.compile(
    r"\b(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|june?|july?|aug(ust)?|sep(tember)?|oct(ober)?|nov(ember)?|dec(ember)?"
    r"|q[1-4]|quarter|fy\s?\d{2,4}|financial year|fiscal|month|week|year|ytd|mtd|today|yesterday|last \d+ days?|"
    r"since|between|before|after|as of|\d{4}-\d{2}(-\d{2})?|20\d{2})\b", re.I)
_DATE_PREDICATE = re.compile(
    r"(date|_at|_on|_dt|month|year|period|quarter|day)\w*\s*(>=|<=|>|<|=|between|in\b)|"
    r"\b(date_trunc|extract|to_char|date_part|interval|current_date|now\(\))|'\d{4}-\d{2}-\d{2}'|"
    r"between\s+'\d{4}", re.I)


def clean(sql) -> str:
    text = _FENCE.sub("", as_text(sql).strip())
    return text.strip().rstrip(";").strip()


def _strip_literals(sql: str) -> str:
    sql = re.sub(r"'(?:''|[^'])*'", "''", sql)
    sql = re.sub(r"--[^\n]*", " ", sql)
    return re.sub(r"/\*.*?\*/", " ", sql, flags=re.S)


@rule("sql.parses", label="SQL is well-formed", category="sql",
      inputs=[{"name": "sql", "label": "SQL", "required": True}],
      description="A SELECT or WITH query with balanced parentheses and quotes and a select list. "
                  "Checked without a database; execution errors are caught by 'Runs without error'.")
def parses(inp, params):
    sql = clean(inp["sql"])
    if not sql or sql.startswith("--"):
        return 0.0, "no SQL was generated", ["no SQL"]
    issues = []
    if sql.count("'") % 2:
        issues.append("unbalanced quote")
    body = _strip_literals(sql)
    if body.count("(") != body.count(")"):
        issues.append("unbalanced parentheses")
    if not re.match(r"(?is)^\s*(select|with)\b", body):
        issues.append("does not start with SELECT or WITH")
    elif not re.search(r"(?is)\bselect\b\s+\S", body):
        issues.append("empty select list")
    if re.search(r"(?i)\b(from|where|join|on|and|or|by)\s*$", body):
        issues.append("ends in the middle of a clause")
    return (0.0 if issues else 1.0), ("well-formed" if not issues else "; ".join(issues)), issues


@rule("sql.read_only", label="Single read-only statement", category="sql",
      inputs=[{"name": "sql", "label": "SQL", "required": True}],
      description="Exactly one SELECT / WITH statement and no write or DDL keyword.")
def read_only(inp, params):
    sql = clean(inp["sql"])
    body = _strip_literals(sql)
    issues = []
    if ";" in body:
        issues.append("more than one statement")
    if not re.match(r"(?is)^\s*(select|with)\b", body):
        issues.append("not a SELECT / WITH query")
    writes = sorted({m.group(1).upper() for m in _WRITE.finditer(body)})
    if writes:
        issues.append(f"write keyword(s): {', '.join(writes)}")
    return (0.0 if issues else 1.0), ("read-only" if not issues else "; ".join(issues)), issues


@rule("sql.clauses", label="Must / must-not clauses", category="sql",
      inputs=[{"name": "sql", "label": "SQL", "required": True}],
      params=[{"key": "must", "label": "Must contain (regex, one per line)", "type": "list", "default": []},
              {"key": "must_not", "label": "Must not contain (regex, one per line)", "type": "list", "default": []}],
      description="Patterns the SQL must or must not contain, e.g. 'GROUP BY', 'status\\s*=\\s*'active'', 'SELECT \\*'.")
def clauses(inp, params):
    sql = clean(inp["sql"])
    must, must_not = as_list(params.get("must")), as_list(params.get("must_not"))
    total = len(must) + len(must_not)
    if not total:
        return 1.0, "no clauses set", []
    issues = [f"missing: {p}" for p in must if not re.search(p, sql, re.I | re.S)]
    issues += [f"present: {p}" for p in must_not if re.search(p, sql, re.I | re.S)]
    return 1 - len(issues) / total, f"{total - len(issues)} of {total} clause rules met", issues


def tables_in(sql: str) -> set:
    body = _strip_literals(clean(sql))
    ctes = {m.group(1).casefold() for m in re.finditer(r"(?i)(?:with|,)\s*([a-zA-Z_]\w*)\s+as\s*\(", body)}
    return {norm_name(m.group(1)) for m in _TABLE_REF.finditer(body)} - ctes


@rule("sql.tables_used", label="Uses expected tables", category="sql",
      inputs=[{"name": "sql", "label": "SQL", "required": True},
              {"name": "expected", "label": "Expected tables", "required": True, "expected": True}],
      params=[{"key": "allow_extra", "label": "Allow extra tables", "type": "bool", "default": True}],
      description="The tables in FROM / JOIN include every expected table (and, if set, no others).")
def tables_used(inp, params):
    used = tables_in(as_text(inp["sql"]))
    expected = {norm_name(t) for t in as_list(inp["expected"]) if as_text(t).strip()}
    if not expected:
        raise ValueError("no expected tables")
    missing, extra = expected - used, used - expected
    score = len(expected & used) / len(expected)
    issues = [f"missing table: {t}" for t in sorted(missing)]
    if not params.get("allow_extra", True) and extra:
        issues += [f"extra table: {t}" for t in sorted(extra)]
        score = min(score, 0.5)
    return score, f"uses {', '.join(sorted(used)) or 'no tables'}", issues


@rule("sql.date_filter", label="Date filter when a period is asked", category="sql",
      inputs=[{"name": "sql", "label": "SQL", "required": True},
              {"name": "question", "label": "Question", "required": True}],
      description="If the question names a period (a month, quarter, year, 'last 30 days', a date), the "
                  "SQL filters on a date.")
def date_filter(inp, params):
    question = as_text(inp["question"])
    period = _PERIOD_WORDS.search(question)
    if not period:
        return 1.0, "the question names no period", []
    body = _strip_literals(clean(inp["sql"])) + " " + " ".join(re.findall(r"'[^']*'", clean(inp["sql"])))
    where = re.split(r"(?i)\bwhere\b", body, maxsplit=1)
    has = bool(_DATE_PREDICATE.search(where[1] if len(where) > 1 else "")) or bool(
        re.search(r"(?i)\bhaving\b.*(date|month|year)", body))
    return (1.0 if has else 0.0), (f"period '{period.group(0)}' asked; " + ("date filter present" if has else "no date filter")), \
        ([] if has else [f"missing date filter for '{period.group(0)}'"])


@rule("sql.executes", label="Runs without error", category="sql",
      inputs=[{"name": "error", "label": "Execution error", "required": False},
              {"name": "row_count", "label": "Row count", "required": False}],
      description="The SQL ran without a database error.")
def executes(inp, params):
    err = inp.get("error")
    if err and err is not True:
        return 0.0, "the query failed", [as_text(err)[:200]]
    if err is True:
        return 0.0, "the query failed", ["execution error"]
    return 1.0, f"ran; {inp.get('row_count') if inp.get('row_count') is not None else '?'} rows", []


def expected_result(value):
    """{"columns", "rows"} from a stored snapshot, a list of dicts, a list
    of lists or a scalar."""
    from regression.reference import ResultSet

    if isinstance(value, dict) and "rows" in value:
        return ResultSet(columns=list(value.get("columns") or []), rows=[list(r) for r in value["rows"]])
    if isinstance(value, list):
        if value and isinstance(value[0], dict):
            cols = list(value[0].keys())
            return ResultSet(columns=cols, rows=[[r.get(c) for c in cols] for r in value])
        if value and isinstance(value[0], (list, tuple)):
            return ResultSet(columns=[f"c{i}" for i in range(len(value[0]))], rows=[list(r) for r in value])
        return ResultSet(columns=["value"], rows=[[v] for v in value])
    return ResultSet(columns=["value"], rows=[[value]])


@rule("sql.result_match", label="Result matches reference by value", category="sql",
      inputs=[{"name": "columns", "label": "Result columns", "required": False},
              {"name": "rows", "label": "Result rows", "required": False},
              {"name": "message", "label": "Answer text (scalar fallback)", "required": False},
              {"name": "expected", "label": "Expected result", "required": True, "expected": True},
              {"name": "compare", "label": "Compare spec", "required": False, "expected": True}],
      params=[{"key": "mode", "label": "Compare (unless the row sets it)", "type": "select", "default": "set",
               "options": [["set", "Rows, any order"], ["ordered", "Rows, in order"], ["scalar", "One value"],
                           ["empty", "No rows"]]},
              {"key": "tolerance", "label": "Relative tolerance", "type": "number", "default": 0.0005}],
      description="Rows returned match the expected rows by value (column names ignored), with column "
                  "mapping, ordered or unordered, and tolerance; partial when some columns match.")
def result_match(inp, params):
    from regression.bank import Question
    from regression.evaluator import FAIL, PARTIAL, PASS, _grade_scalar, _grade_table

    compare = dict(inp.get("compare") or {}) if isinstance(inp.get("compare"), dict) else {}
    mode = compare.get("mode") or params.get("mode") or "set"
    compare["mode"] = mode
    tol = float(compare.get("tolerance", params.get("tolerance", 0.0005)))
    expected = expected_result(inp["expected"])
    cols = list(inp.get("columns") or [])
    rows = [list(r) if isinstance(r, (list, tuple)) else [r] for r in inp.get("rows") or []]
    if mode == "empty":
        ok = not rows
        return (1.0 if ok else 0.0), ("no rows, as expected" if ok else f"{len(rows)} rows; expected none"), ([] if ok else ["rows returned"])
    if mode == "scalar":
        verdict = _grade_scalar(expected, cols, rows, as_text(inp.get("message")), tol)
    else:
        q = Question(id="eval", domain="", category="", sources=[], question="", compare=compare)
        verdict = _grade_table(q, expected, cols, rows, tol)
    score = {PASS: 1.0, PARTIAL: 0.5, FAIL: 0.0}.get(verdict.status, 0.0)
    issues = [] if verdict.status == PASS else [verdict.detail[:200]]
    issues += [f"unmatched column: {c}" for c in verdict.missing_columns]
    return score, verdict.detail[:300], issues


@rule("sql.row_count", label="Row count in range", category="sql",
      inputs=[{"name": "row_count", "label": "Row count", "required": True},
              {"name": "expected", "label": "Expected result (for its row count)", "required": False, "expected": True}],
      params=[{"key": "min", "label": "Minimum (blank: expected count)", "type": "number", "default": None},
              {"key": "max", "label": "Maximum (blank: expected count)", "type": "number", "default": None}],
      description="The row count lies in the range, or equals the expected result's row count.")
def row_count(inp, params):
    n = int(inp["row_count"] or 0)
    lo, hi = params.get("min"), params.get("max")
    if lo in (None, "") and hi in (None, ""):
        if inp.get("expected") is None:
            raise ValueError("set a range or provide an expected result")
        want = expected_result(inp["expected"]).row_count
        lo = hi = want
    ok = (lo in (None, "") or n >= float(lo)) and (hi in (None, "") or n <= float(hi))
    return (1.0 if ok else 0.0), f"{n} rows (allowed {lo if lo not in (None, '') else ''}–{hi if hi not in (None, '') else ''})", \
        ([] if ok else [f"{n} rows"])


@rule("sql.empty_expected", label="Empty result when expected", category="sql",
      inputs=[{"name": "row_count", "label": "Row count", "required": True},
              {"name": "expected", "label": "Expected result", "required": True, "expected": True},
              {"name": "compare", "label": "Compare spec", "required": False, "expected": True}],
      description="When the correct answer has no rows, no rows are returned (and vice versa).")
def empty_expected(inp, params):
    compare = inp.get("compare") if isinstance(inp.get("compare"), dict) else {}
    want_empty = compare.get("mode") == "empty" or expected_result(inp["expected"]).row_count == 0
    n = int(inp["row_count"] or 0)
    ok = (n == 0) == want_empty
    return (1.0 if ok else 0.0), f"{n} rows; {'empty' if want_empty else 'rows'} expected", ([] if ok else ["wrong emptiness"])
