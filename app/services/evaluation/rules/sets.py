"""Sets and structure: precision / recall / F1 of names against expected,
JSON schema, field equals, required keys, plan join path, chart fields."""
from __future__ import annotations

import json
import re

from . import as_list, as_text, rule


def norm_name(value, strip_qualifier: bool = False) -> str:
    """'public.Loans' -> 'loans'; 'Loans<Database>' -> 'loans';
    with strip_qualifier 'loans.branch_id' -> 'branch_id'."""
    text = re.sub(r"<[^>]*>$", "", as_text(value)).strip().strip('"`[]').casefold()
    if text.startswith("public."):
        text = text[len("public."):]
    if strip_qualifier and "." in text:
        text = text.rsplit(".", 1)[1]
    return text


def _names(value, strip_qualifier=False):
    items = value
    if isinstance(value, str):
        items = [p for p in re.split(r"[,;\n|]", value) if p.strip()]
    out = []
    for v in as_list(items):
        if isinstance(v, dict):  # e.g. {"name": ...} or {"function", "column"}
            v = v.get("name") or v.get("column") or v.get("table") or json.dumps(v, sort_keys=True)
        n = norm_name(v, strip_qualifier)
        if n:
            out.append(n)
    return set(out)


@rule("set.prf", label="Precision / recall / F1", category="sets",
      inputs=[{"name": "actual", "label": "Names produced", "required": True},
              {"name": "expected", "label": "Expected names", "required": True, "expected": True}],
      params=[{"key": "metric", "label": "Score", "type": "select", "default": "recall",
               "options": [["recall", "Recall (expected found)"], ["precision", "Precision (nothing unneeded)"],
                           ["f1", "F1"]]},
              {"key": "strip_qualifier", "label": "Ignore table prefixes on column names", "type": "bool", "default": True}],
      description="Compares a set of tables, columns, documents or sources with the expected set "
                  "(case, schema prefix and source tags ignored).")
def prf(inp, params):
    sq = bool(params.get("strip_qualifier", True))
    actual, expected = _names(inp["actual"], sq), _names(inp["expected"], sq)
    if not expected:
        raise ValueError("the expected list is empty")
    hit = actual & expected
    precision = len(hit) / len(actual) if actual else 0.0
    recall = len(hit) / len(expected)
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    metric = params.get("metric", "recall")
    score = {"precision": precision, "recall": recall, "f1": f1}.get(metric, recall)
    issues = [f"missing: {m}" for m in sorted(expected - actual)]
    if metric in ("precision", "f1"):
        issues += [f"unneeded: {u}" for u in sorted(actual - expected)]
    return score, f"precision {precision:.2f}, recall {recall:.2f}, F1 {f1:.2f}", issues


@rule("set.mentions", label="Expected names mentioned", category="sets",
      inputs=[{"name": "actual", "label": "Text or list (e.g. filters)", "required": True},
              {"name": "expected", "label": "Names to find", "required": True, "expected": True}],
      params=[{"key": "strip_qualifier", "label": "Match on the bare column name", "type": "bool", "default": True}],
      description="Each expected name (e.g. a column) appears somewhere in the text, e.g. filters on the "
                  "expected columns.")
def mentions(inp, params):
    text = as_text(inp["actual"]).casefold()
    names = sorted(_names(inp["expected"], bool(params.get("strip_qualifier", True))))
    if not names:
        raise ValueError("nothing to look for")
    found = [n for n in names if re.search(rf"\b{re.escape(n)}\b", text)]
    return len(found) / len(names), f"{len(found)} of {len(names)} mentioned", \
        [f"not mentioned: {n}" for n in names if n not in found]


def _parse(value):
    if isinstance(value, (dict, list)):
        return value
    text = as_text(value).strip()
    if not text:
        return None
    return json.loads(text)


@rule("json.schema_valid", label="JSON schema valid", category="sets",
      inputs=[{"name": "actual", "label": "JSON value", "required": True}],
      params=[{"key": "schema", "label": "JSON schema", "type": "json", "default": {"type": "object"}}],
      description="The value (or text holding JSON) validates against the JSON schema.")
def schema_valid(inp, params):
    from jsonschema import Draft202012Validator

    try:
        value = _parse(inp["actual"])
    except ValueError as e:
        return 0.0, "not valid JSON", [str(e)[:200]]
    schema = params.get("schema") or {"type": "object"}
    if isinstance(schema, str):
        schema = json.loads(schema)
    errors = sorted(Draft202012Validator(schema).iter_errors(value), key=lambda e: list(e.path))
    if errors:
        return 0.0, f"{len(errors)} schema error(s)", [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}"[:200] for e in errors[:8]]
    return 1.0, "valid", []


@rule("json.field_equals", label="Field equals", category="sets",
      inputs=[{"name": "actual", "label": "Object", "required": True},
              {"name": "expected", "label": "Expected value", "required": True, "expected": True}],
      params=[{"key": "field", "label": "Field path (a.b.c; blank: the value itself)", "type": "text", "default": ""},
              {"key": "case_sensitive", "label": "Case sensitive", "type": "bool", "default": False}],
      description="A field of a JSON object (e.g. chart.type) equals the expected value.")
def field_equals(inp, params):
    try:
        value = _parse(inp["actual"]) if not isinstance(inp["actual"], (str, int, float, bool)) or params.get("field") else inp["actual"]
    except ValueError:
        value = inp["actual"]
    for key in [k for k in (params.get("field") or "").split(".") if k]:
        value = value.get(key) if isinstance(value, dict) else None
    cs = bool(params.get("case_sensitive"))
    got = as_text(value).strip()
    accepted = [as_text(e).strip() for e in as_list(inp["expected"])]
    ok = (got in accepted) if cs else (got.casefold() in [a.casefold() for a in accepted])
    return (1.0 if ok else 0.0), f"{params.get('field') or 'value'} = '{got[:60]}'", ([] if ok else [f"expected {' / '.join(accepted)[:80]}"])


@rule("json.required_keys", label="Required parameters present", category="sets",
      inputs=[{"name": "actual", "label": "Object", "required": True}],
      params=[{"key": "keys", "label": "Required keys (one per line)", "type": "list", "default": []}],
      description="Each listed key is present and not empty in the object (e.g. API call parameters).")
def required_keys(inp, params):
    try:
        value = _parse(inp["actual"]) or {}
    except ValueError:
        return 0.0, "not valid JSON", ["could not read the parameters"]
    keys = [k for k in as_list(params.get("keys")) if str(k).strip()]
    if not keys:
        return 1.0, "no keys required", []
    missing = [k for k in keys if not isinstance(value, dict) or value.get(k) in (None, "", [], {})]
    return 1 - len(missing) / len(keys), f"{len(keys) - len(missing)} of {len(keys)} present", [f"missing: {m}" for m in missing]


@rule("plan.join_path", label="Join path exists", category="sets",
      inputs=[{"name": "tables", "label": "Tables in the plan", "required": True},
              {"name": "joins", "label": "Joins in the plan", "required": False}],
      description="With more than one table, the plan's joins connect every table (no table is left "
                  "unjoined, which would give a cross join or a dropped filter).")
def join_path(inp, params):
    tables = sorted(_names(inp["tables"]))
    if len(tables) < 2:
        return 1.0, "single table, no join needed", []
    parent = {t: t for t in tables}

    def find(t):
        while parent[t] != t:
            parent[t] = parent[parent[t]]
            t = parent[t]
        return t

    for j in as_list(inp.get("joins")):
        text = as_text(j).casefold()
        linked = [t for t in tables if re.search(rf"\b{re.escape(t)}\.", text)]
        for a, b in zip(linked, linked[1:]):
            parent[find(a)] = find(b)
    groups = {}
    for t in tables:
        groups.setdefault(find(t), []).append(t)
    if len(groups) == 1:
        return 1.0, f"all {len(tables)} tables joined", []
    parts = [" + ".join(g) for g in groups.values()]
    return 0.0, f"{len(groups)} disconnected groups", [f"not joined: {' | '.join(parts)}"]


@rule("chart.fields_exist", label="Chart fields exist", category="sets",
      inputs=[{"name": "chart", "label": "Chart spec", "required": True},
              {"name": "columns", "label": "Result columns", "required": True}],
      description="Every field the chart spec refers to (x, y, series, labels) is a column of the result.")
def chart_fields(inp, params):
    chart = inp["chart"] if isinstance(inp["chart"], dict) else {}
    cols = {norm_name(c) for c in as_list(inp["columns"])}
    fields = []
    for key in ("x", "y", "x_axis", "y_axis", "x_field", "y_field", "series", "label", "labels", "value", "category"):
        v = chart.get(key)
        if isinstance(v, str):
            fields.append(v)
        elif isinstance(v, list):
            fields += [x for x in v if isinstance(x, str)]
    if not fields:
        return 1.0, "the chart names no fields", []
    missing = [f for f in fields if norm_name(f) not in cols]
    return 1 - len(missing) / len(fields), f"{len(fields) - len(missing)} of {len(fields)} fields exist", [f"no column: {m}" for m in missing]
