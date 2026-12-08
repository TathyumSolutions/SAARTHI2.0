"""Number rules: equals within tolerance, within a range, and the numeric
fact check (every figure in a text traceable to the data)."""
from __future__ import annotations

import re

from . import as_list, as_text, rule

_NUMBER = re.compile(r"-?\d[\d,]*(?:\.\d+)?")


def to_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, (list, tuple)) and len(value) == 1:
        return to_number(value[0])
    text = as_text(value).strip().replace("₹", "").replace(",", "").rstrip("%").strip()
    try:
        return float(text)
    except ValueError:
        match = _NUMBER.search(as_text(value))
        return float(match.group(0).replace(",", "")) if match else None


def close(a: float, b: float, abs_tol: float, rel_tol: float, pct_flex: bool = True) -> bool:
    scales = (1.0, 100.0, 0.01) if pct_flex else (1.0,)
    return any(abs(a * s - b) <= max(abs_tol, rel_tol * abs(b)) for s in scales)


@rule("number.equals", label="Value equals expected", category="numbers",
      inputs=[{"name": "actual", "label": "Value", "required": True},
              {"name": "expected", "label": "Expected", "required": True, "expected": True}],
      params=[{"key": "abs_tol", "label": "Absolute tolerance", "type": "number", "default": 0.011},
              {"key": "rel_tol", "label": "Relative tolerance", "type": "number", "default": 0.0005},
              {"key": "pct_flex", "label": "Accept % as a fraction and vice versa", "type": "bool", "default": True}],
      description="A number equals the expected one within an absolute or relative tolerance.")
def equals(inp, params):
    a, e = to_number(inp["actual"]), to_number(inp["expected"])
    if a is None:
        return 0.0, f"no number in '{as_text(inp['actual'])[:60]}'", ["value is not a number"]
    if e is None:
        raise ValueError(f"expected value '{as_text(inp['expected'])[:60]}' is not a number")
    ok = close(a, e, float(params.get("abs_tol", 0.011)), float(params.get("rel_tol", 0.0005)),
               bool(params.get("pct_flex", True)))
    return (1.0 if ok else 0.0), f"{a:g} vs expected {e:g}", ([] if ok else [f"{a:g} ≠ {e:g}"])


@rule("number.range", label="Value within range", category="numbers",
      inputs=[{"name": "actual", "label": "Value", "required": True}],
      params=[{"key": "min", "label": "Minimum (blank: none)", "type": "number", "default": None},
              {"key": "max", "label": "Maximum (blank: none)", "type": "number", "default": None}],
      description="A number lies between the minimum and maximum (inclusive).")
def in_range(inp, params):
    a = to_number(inp["actual"])
    if a is None:
        return 0.0, "no number", ["value is not a number"]
    lo, hi = params.get("min"), params.get("max")
    ok = (lo in (None, "") or a >= float(lo)) and (hi in (None, "") or a <= float(hi))
    bounds = f"{'' if lo in (None, '') else lo}–{'' if hi in (None, '') else hi}"
    return (1.0 if ok else 0.0), f"{a:g} (allowed {bounds})", ([] if ok else [f"{a:g} outside {bounds}"])


@rule("number.grounded", label="Figures grounded in the data", category="numbers",
      inputs=[{"name": "actual", "label": "Text with figures", "required": True},
              {"name": "question", "label": "Question", "required": False},
              {"name": "rows", "label": "Rows (list of lists)", "required": False},
              {"name": "columns", "label": "Columns", "required": False},
              {"name": "context", "label": "Other source text", "required": False},
              {"name": "totals", "label": "Combined totals", "required": False}],
      params=[{"key": "tolerance_pct", "label": "Tolerance (%)", "type": "number", "default": 1.0},
              {"key": "ignore_upto", "label": "Ignore whole numbers up to", "type": "number", "default": 10}],
      description="Every figure in the text is in the rows or source text, or a simple aggregate of "
                  "them (the Guardrails numeric fact check). Score = share of figures verified.")
def grounded(inp, params):
    from app.services.guardrails.evaluators.numeric_grounding import check

    cols = list(inp.get("columns") or [])
    table = []
    for r in inp.get("rows") or []:
        if isinstance(r, dict):
            table.append(r)
        elif isinstance(r, (list, tuple)):
            table.append({(cols[i] if i < len(cols) else f"c{i}"): v for i, v in enumerate(r)})
    contexts = [as_text(c) for c in as_list(inp.get("context"))]
    totals = inp.get("totals") if isinstance(inp.get("totals"), dict) else None
    result = check(as_text(inp["actual"]), as_text(inp.get("question")), table, totals, contexts,
                   tolerance_pct=float(params.get("tolerance_pct", 1.0)),
                   ignore_small_integers_upto=float(params.get("ignore_upto", 10)))
    checked, unverified = result["checked"], result["unverified"]
    if not result["applicable"]:
        return 0.0, "the text states figures but there is no data to check them against", \
            [f"unverifiable: {u}" for u in unverified[:10]]
    if not checked:
        return 1.0, "no figures to check", []
    score = 1 - len(unverified) / checked
    return score, f"{checked - len(unverified)} of {checked} figures found in the data", \
        [f"not in the data: {u}" for u in unverified[:10]]


@rule("number.totals_match", label="Totals equal expected", category="numbers",
      inputs=[{"name": "actual", "label": "Totals (name → value)", "required": True},
              {"name": "expected", "label": "Expected totals", "required": True, "expected": True}],
      params=[{"key": "rel_tol", "label": "Relative tolerance", "type": "number", "default": 0.001}],
      description="Each expected total is present (by name, case-insensitive) and equal within tolerance.")
def totals_match(inp, params):
    actual = {str(k).casefold(): v for k, v in (inp["actual"] or {}).items()} if isinstance(inp["actual"], dict) else {}
    expected = inp["expected"] if isinstance(inp["expected"], dict) else {}
    if not expected:
        raise ValueError("expected totals must be an object of name → value")
    issues, ok = [], 0
    for name, value in expected.items():
        got = actual.get(str(name).casefold())
        a, e = to_number(got), to_number(value)
        if a is not None and e is not None and close(a, e, 0.011, float(params.get("rel_tol", 0.001)), False):
            ok += 1
        else:
            issues.append(f"{name}: {got} vs expected {value}")
    return ok / len(expected), f"{ok} of {len(expected)} totals match", issues
