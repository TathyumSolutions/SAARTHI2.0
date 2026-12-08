"""Resolves an evaluator's named inputs against a trace and a dataset row.

Paths:
    question                    the question as asked
    <stage>.<field>[.<key>...]  a recorded field, e.g. sql_generator.sql,
                                execution.row_count, routing.tools
    row.<column>                a dataset column, e.g. row.expected_facts
    params.<name>               a {{placeholder}} value
    trace.<key>                 run-level values: route, duration_ms, cost_usd, tokens
    b.<stage>.<field>           the other trace, for A vs B evaluators

A path that resolves to nothing (absent, None or "") is MISSING; the
evaluator then reports "skipped: no expected value" rather than failing.
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional

from .stages import STAGE_BY_KEY


class _Missing:
    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING = _Missing()

LIST_COLUMNS = {"tags", "expected_sources", "expected_tables", "expected_columns", "expected_documents",
                "expected_facts", "must_not_contain"}
BOOL_COLUMNS = {"expected_refusal", "expected_clarification", "expected_valid"}
JSON_COLUMNS = {"params", "compare", "expected_result", "expected_totals"}


def _walk(value: Any, keys) -> Any:
    for k in keys:
        if isinstance(value, dict):
            if k not in value:
                return MISSING
            value = value[k]
        elif isinstance(value, list) and k.isdigit():
            i = int(k)
            if i >= len(value):
                return MISSING
            value = value[i]
        else:
            return MISSING
    return value


def _empty(value: Any) -> bool:
    return value is MISSING or value is None or (isinstance(value, str) and not value.strip())


def normalise_column(name: str, value: Any) -> Any:
    """Dataset cells arrive as text from CSV/Excel: lists as JSON or
    "a; b" / one per line, booleans as yes/no, JSON as text."""
    if value is None:
        return None
    if name in LIST_COLUMNS:
        if isinstance(value, list):
            return [str(v).strip() for v in value if str(v).strip()]
        text = str(value).strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                return [str(v).strip() for v in json.loads(text) if str(v).strip()]
            except ValueError:
                pass
        sep = "\n" if "\n" in text else (";" if ";" in text else ("|" if "|" in text else ","))
        return [p.strip() for p in text.split(sep) if p.strip()]
    if name in BOOL_COLUMNS:
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in ("", "none", "null"):
            return None
        return text in ("1", "true", "yes", "y")
    if name in JSON_COLUMNS:
        if isinstance(value, (dict, list)):
            return value
        text = str(value).strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError:
            return text
    return value


def resolve(path: str, trace: Dict[str, Any], row: Optional[Dict[str, Any]] = None,
            other: Optional[Dict[str, Any]] = None) -> Any:
    if not path:
        return MISSING
    parts = str(path).strip().split(".")
    head = parts[0]
    if head == "question" and len(parts) == 1:
        value = trace.get("question")
    elif head in ("row", "expected"):
        col = parts[1] if len(parts) > 1 else ""
        raw = (row or {}).get(col, MISSING)
        if col == "expected_result" and _empty(raw):
            # The rows reference_sql returned when it was last snapshotted.
            raw = (row or {}).get("reference_snapshot", MISSING)
        value = MISSING if raw is MISSING else normalise_column(col, raw)
        value = _walk(value, parts[2:]) if len(parts) > 2 else value
    elif head == "params":
        params = {**(trace.get("params") or {}), **((row or {}).get("params") or {})} \
            if isinstance((row or {}).get("params"), dict) else dict(trace.get("params") or {})
        value = _walk(params, parts[1:])
    elif head == "trace":
        value = _walk(trace, parts[1:])
    elif head == "b":
        return resolve(".".join(parts[1:]), other or {}, row) if other else MISSING
    elif head in STAGE_BY_KEY:
        value = _walk((trace.get("stages") or {}).get(head) or {}, parts[1:])
    else:
        value = MISSING
    return MISSING if _empty(value) else value


def stage_ran(trace: Dict[str, Any], stage: str) -> bool:
    return bool(((trace.get("stages") or {}).get(stage) or {}).get("ran"))
