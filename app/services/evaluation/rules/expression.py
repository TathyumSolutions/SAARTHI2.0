"""Expression rule: a condition over recorded fields, e.g.

    execution.row_count > 0 and final_answer.format == "chart"
    len(routing.tools) == 1 and "loans" in query_sense.tables

The expression is parsed with Python's ast module and only a small,
fixed set of node types is evaluated: literals, names and dotted field
paths, comparisons, and / or / not, arithmetic, indexing and a few named
functions. No attribute of a Python object, no import, no call outside the
list below, no lambda or comprehension is ever evaluated - there is no way
to run arbitrary code.

Names resolve as field paths (see fields.py); the aliases `result` and
`output` mean the execution stage and the final answer.
"""
from __future__ import annotations

import ast
import operator
import re

from . import as_text, rule

MAX_LENGTH = 500
ALIASES = {"result": "execution", "output": "final_answer", "expected": "row"}

_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod}
_CMP = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le,
        ast.Gt: operator.gt, ast.GtE: operator.ge,
        ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}


def _num(v):
    try:
        return float(str(v).replace(",", "")) if v is not None else None
    except ValueError:
        return None


FUNCTIONS = {
    "len": lambda v: len(v) if v is not None else 0,
    "lower": lambda v: as_text(v).lower(),
    "upper": lambda v: as_text(v).upper(),
    "number": _num,
    "abs": abs, "min": min, "max": max, "round": round,
    "contains": lambda text, part: as_text(part).casefold() in as_text(text).casefold(),
    "matches": lambda text, pattern: bool(re.search(as_text(pattern), as_text(text), re.I)),
    "empty": lambda v: v in (None, "", [], {}),
}


class ExpressionError(ValueError):
    pass


def _path(node) -> str:
    if isinstance(node, ast.Name):
        return ALIASES.get(node.id, node.id)
    if isinstance(node, ast.Attribute):
        if node.attr.startswith("_"):
            raise ExpressionError("names starting with _ are not allowed")
        return f"{_path(node.value)}.{node.attr}"
    raise ExpressionError("only field names can be followed by .")


def evaluate(expr: str, resolve):
    """resolve(path) -> value or None. Raises ExpressionError."""
    from ..fields import MISSING

    if len(expr) > MAX_LENGTH:
        raise ExpressionError(f"expression longer than {MAX_LENGTH} characters")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise ExpressionError(f"syntax error: {e.msg}")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (str, int, float, bool)) or node.value is None:
                return node.value
            raise ExpressionError("unsupported literal")
        if isinstance(node, (ast.Name, ast.Attribute)):
            if isinstance(node, ast.Name) and node.id in ("True", "False", "None"):
                return {"True": True, "False": False, "None": None}[node.id]
            value = resolve(_path(node))
            return None if value is MISSING else value
        if isinstance(node, (ast.List, ast.Tuple)):
            return [ev(e) for e in node.elts]
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                result = True
                for v in node.values:
                    result = ev(v)
                    if not result:
                        return result
                return result
            result = False
            for v in node.values:
                result = ev(v)
                if result:
                    return result
            return result
        if isinstance(node, ast.UnaryOp):
            v = ev(node.operand)
            if isinstance(node.op, ast.Not):
                return not v
            if isinstance(node.op, ast.USub):
                return -v
            raise ExpressionError("unsupported operator")
        if isinstance(node, ast.BinOp):
            fn = _BIN.get(type(node.op))
            if fn is None:
                raise ExpressionError("unsupported operator")
            left, right = ev(node.left), ev(node.right)
            if isinstance(left, str) or isinstance(right, str):
                if isinstance(node.op, ast.Add) and isinstance(left, str) and isinstance(right, str):
                    return left + right
                raise ExpressionError("arithmetic on text")
            return fn(left, right)
        if isinstance(node, ast.Compare):
            left = ev(node.left)
            for op, comp in zip(node.ops, node.comparators):
                right = ev(comp)
                fn = _CMP.get(type(op))
                if fn is None:
                    raise ExpressionError("unsupported comparison")
                try:
                    ok = fn(left, right)
                except TypeError:
                    ln, rn = _num(left), _num(right)
                    if ln is None or rn is None:
                        return False
                    ok = fn(ln, rn)
                if not ok:
                    return False
                left = right
            return True
        if isinstance(node, ast.Subscript):
            container = ev(node.value)
            key = ev(node.slice)
            try:
                return container[key]
            except (KeyError, IndexError, TypeError):
                return None
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS or node.keywords:
                raise ExpressionError(f"only these functions are allowed: {', '.join(sorted(FUNCTIONS))}")
            return FUNCTIONS[node.func.id](*[ev(a) for a in node.args])
        if isinstance(node, ast.IfExp):
            return ev(node.body) if ev(node.test) else ev(node.orelse)
        raise ExpressionError(f"'{type(node).__name__}' is not allowed in an expression")

    return ev(tree)


def check_syntax(expr: str) -> None:
    evaluate(expr, lambda path: None)


@rule("expression", label="Expression", category="expression",
      inputs=[],
      params=[{"key": "expression", "label": "Condition", "type": "text",
               "default": 'execution.row_count > 0 and final_answer.format != "error"'}],
      description="A condition over recorded fields and dataset columns, e.g. "
                  "execution.row_count > 0 and final_answer.format == \"chart\". Sandboxed: no code runs.")
def expression(inp, params):
    expr = (params.get("expression") or "").strip()
    if not expr:
        return 1.0, "no condition set", []
    try:
        value = evaluate(expr, inp["__resolve__"])
    except ExpressionError:
        raise
    except Exception as e:  # a type mismatch in the data, not in the rule
        return 0.0, f"could not evaluate: {type(e).__name__}", [str(e)[:200]]
    ok = bool(value)
    return (1.0 if ok else 0.0), f"condition is {'true' if ok else 'false'}", ([] if ok else [f"false: {expr[:120]}"])
