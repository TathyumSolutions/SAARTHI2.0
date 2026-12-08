"""Rule-based evaluator types.

Each type is a pure function of its resolved inputs and parameters and
returns (score 0..1, reasons, issues) or a Verdict. They are deterministic:
the same recorded fields always give the same result.

A type declares its inputs (variables the evaluator maps to recorded
fields or dataset columns) and its parameters (rendered as a form by the
Evaluators tab). Register a type with @rule(...) in one of the modules
below; importing this package imports them all.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List

RULE_TYPES: Dict[str, Dict[str, Any]] = {}

CATEGORIES = {
    "text": "Text",
    "numbers": "Numbers",
    "sets": "Sets and structure",
    "sql": "SQL",
    "retrieval": "Retrieval",
    "safety": "Safety",
    "operational": "Operational",
    "expression": "Expression",
}


def rule(key: str, *, label: str, category: str, inputs: List[Dict[str, Any]],
         params: List[Dict[str, Any]] = (), description: str = "") -> Callable:
    """inputs: [{"name", "label", "required": bool, "expected": bool}] -
    "expected" marks a ground-truth input (a dataset column); when it is
    missing the evaluator is skipped, never failed."""
    def wrap(fn):
        RULE_TYPES[key] = {"key": key, "label": label, "category": category, "inputs": list(inputs),
                           "params": list(params), "description": description, "fn": fn}
        return fn
    return wrap


def public_types() -> List[Dict[str, Any]]:
    return [{k: v for k, v in t.items() if k != "fn"} for t in RULE_TYPES.values()]


def as_list(value: Any) -> List[Any]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return list(value)
    return [value]


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(as_text(v) for v in value)
    if isinstance(value, dict):
        import json
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


from . import text, numbers, sets, sql, retrieval, safety, operational, expression  # noqa: E402,F401
