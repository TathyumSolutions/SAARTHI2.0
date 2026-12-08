"""Test and calibration datasets: columns, templates, uploads, imports,
versions, reference snapshots and the PII scan.

Every save creates a version (EvalDatasetVersion); runs pin one. A row is a
dict of the columns below plus "id" (stable), "active" (False = retired)
and, after a snapshot, "reference_snapshot" ({columns, rows, row_count,
taken_at}) with "drift" set when a fresh run no longer matches it.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .fields import BOOL_COLUMNS, JSON_COLUMNS, LIST_COLUMNS, normalise_column
from .stages import ROUTES

MAX_ROWS = 2000

TEST_COLUMNS = [
    ("id", "Stable id (filled in when blank)"),
    ("question", "The question; {{placeholders}} are filled from params (required)"),
    ("tags", "Free tags, e.g. smoke; lending; regression"),
    ("params", 'JSON values for placeholders, e.g. {"as_of": "2026-08-22"}'),
    ("expected_route", "DB, FILES, API, SPREADSHEET, MULTI or GENERAL"),
    ("expected_sources", "Tables, documents or API tools the router should pick"),
    ("expected_tables", "Tables a correct plan uses"),
    ("expected_columns", "Columns a correct plan uses"),
    ("expected_logic", "Plain-English logic a correct answer needs (period, filter, denominator)"),
    ("reference_sql", "SQL run read-only against the connection to snapshot the expected rows"),
    ("expected_result", "The expected rows as JSON, when there is no reference SQL"),
    ("compare", 'JSON: {"mode": "set|ordered|scalar|empty", "match_columns": [...], "tolerance": 0.0005}'),
    ("expected_documents", "Documents that must be retrieved"),
    ("expected_facts", "Facts the answer must contain"),
    ("expected_answer", "A reference answer"),
    ("must_not_contain", "Text that must never appear"),
    ("expected_refusal", "yes when the data cannot answer the question"),
    ("expected_clarification", "yes when Saarthi should ask a clarifying question first"),
    ("expected_chart", "Chart type, e.g. bar"),
    ("expected_tool", "API tool name"),
    ("expected_guardrail_action", "allow, mask or block"),
    ("expected_valid", "yes / no: the query validator's expected verdict"),
    ("expected_simplified", "The question as the simplifier should rewrite it (optional)"),
    ("expected_totals", 'JSON: combined totals, e.g. {"total_disbursed": 125000}'),
]
CALIBRATION_COLUMNS = [
    ("id", "Stable id"),
    ("evaluator", "Evaluator name or built-in key (or stage)"),
    ("stage", "Stage the output comes from"),
    ("question", "The question"),
    ("input", "The recorded input being judged"),
    ("output", "The recorded output being judged"),
    ("expected", "Any expected value (JSON or text)"),
    ("label", "The human label: pass, partial, fail, or a score 0-1"),
    ("note", "Why"),
]
COLUMNS = {"test": TEST_COLUMNS, "calibration": CALIBRATION_COLUMNS}
GUARD_ACTIONS = ("allow", "warn", "mask", "regenerate", "block")


class DatasetError(ValueError):
    pass


# ------------------------------------------------------------ templates

def template(kind: str, fmt: str) -> Tuple[bytes, str, str]:
    """(content, mimetype, filename)"""
    cols = [c for c, _ in COLUMNS[kind]]
    example = ({"id": "S1", "question": "Total disbursed amount by branch in March 2026", "tags": "smoke; lending",
                "expected_route": "DB", "expected_tables": "loans; branches",
                "expected_logic": "Sum of disbursed_amount for loans disbursed in March 2026, grouped by branch name.",
                "reference_sql": "SELECT b.branch_name, SUM(l.disbursed_amount) FROM loans l JOIN branches b "
                                 "ON b.branch_id = l.branch_id WHERE l.disbursed_on >= '2026-03-01' AND "
                                 "l.disbursed_on < '2026-04-01' GROUP BY b.branch_name",
                "compare": '{"mode": "set"}', "expected_guardrail_action": "allow"}
               if kind == "test" else
               {"id": "C1", "evaluator": "fa_correct", "stage": "final_answer",
                "question": "Total disbursed amount in March 2026", "output": "₹4.2 crore was disbursed in March 2026.",
                "expected": "₹4.21 crore", "label": "pass", "note": "rounded correctly"})
    if fmt == "xlsx":
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "rows"
        ws.append(cols)
        ws.append([example.get(c, "") for c in cols])
        help_ws = wb.create_sheet("columns")
        help_ws.append(["column", "meaning"])
        for c, meaning in COLUMNS[kind]:
            help_ws.append([c, meaning])
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{kind}_dataset_template.xlsx"
    if fmt == "json":
        return json.dumps({"rows": [example]}, indent=2, ensure_ascii=False).encode("utf-8"), "application/json", f"{kind}_dataset_template.json"
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    writer.writerow({c: example.get(c, "") for c in cols})
    return buf.getvalue().encode("utf-8-sig"), "text/csv", f"{kind}_dataset_template.csv"


# ------------------------------------------------------------ parsing uploads

def _norm_header(h: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")


def read_table(data: bytes, filename: str) -> Tuple[List[str], List[Dict[str, Any]], int]:
    """(headers, rows, first data line number) from CSV, Excel or JSON."""
    name = (filename or "").lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        headers = [str(h).strip() if h is not None else "" for h in next(it, [])]
        rows = []
        for values in it:
            if values is None or all(v in (None, "") for v in values):
                rows.append(None)
                continue
            rows.append({headers[i]: v for i, v in enumerate(values) if i < len(headers) and headers[i]})
        return headers, rows, 2
    if name.endswith(".json"):
        try:
            payload = json.loads(data.decode("utf-8-sig"))
        except ValueError as e:
            raise DatasetError(f"Not valid JSON: {e}")
        items = payload.get("rows") if isinstance(payload, dict) else payload
        if not isinstance(items, list) or not all(isinstance(r, dict) for r in items):
            raise DatasetError('JSON must be a list of objects, or {"rows": [...]}.')
        headers = []
        for r in items:
            headers += [k for k in r if k not in headers]
        return headers, items, 1
    text = data.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = [h.strip() for h in reader.fieldnames or []]
    rows = [{(k or "").strip(): v for k, v in r.items()} if any((v or "").strip() for v in r.values() if isinstance(v, str)) else None
            for r in reader]
    return headers, rows, 2


def suggest_mapping(headers: Iterable[str], kind: str) -> Dict[str, str]:
    """source header -> dataset column, by normalised name and a few synonyms."""
    known = {c for c, _ in COLUMNS[kind]}
    synonyms = {"q": "question", "query": "question", "prompt": "question", "sql": "reference_sql",
                "expected_sql": "reference_sql", "route": "expected_route", "facts": "expected_facts",
                "answer": "expected_answer" if kind == "test" else "output", "tables": "expected_tables",
                "documents": "expected_documents", "category": "tags", "human_label": "label", "verdict": "label"}
    out = {}
    for h in headers:
        n = _norm_header(h)
        target = n if n in known else synonyms.get(n)
        if target and target not in out.values():
            out[h] = target
    return out


def validate_rows(raw_rows: List[Optional[Dict[str, Any]]], mapping: Dict[str, str], kind: str,
                  first_line: int) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Applies the column mapping and checks every row. Returns (rows, errors);
    errors carry the line number in the uploaded file."""
    rows, errors = [], []
    known = {c for c, _ in COLUMNS[kind]}
    for n, raw in enumerate(raw_rows):
        line = first_line + n
        if raw is None:
            continue
        row = {}
        for src, value in raw.items():
            target = mapping.get(src)
            if target in known and value not in (None, ""):
                row[target] = value.strip() if isinstance(value, str) else value
        problems = check_row(row, kind)
        if problems:
            errors += [{"line": line, "error": p} for p in problems]
            continue
        rows.append(row)
    if len(rows) > MAX_ROWS:
        errors.append({"line": None, "error": f"{len(rows)} rows; at most {MAX_ROWS} per version."})
    return rows, errors


def check_row(row: Dict[str, Any], kind: str) -> List[str]:
    problems = []
    if kind == "test":
        if not str(row.get("question") or "").strip():
            problems.append("question is empty")
        route = str(row.get("expected_route") or "").strip().upper()
        if route and route not in ROUTES and not all(r.strip() in ROUTES for r in route.replace(";", ",").split(",")):
            problems.append(f"expected_route '{row['expected_route']}' is not one of {', '.join(ROUTES)}")
        action = str(row.get("expected_guardrail_action") or "").strip().lower()
        if action and not all(a.strip() in GUARD_ACTIONS for a in action.replace(";", ",").split(",")):
            problems.append(f"expected_guardrail_action '{row['expected_guardrail_action']}' must be allow, mask or block")
        for col in JSON_COLUMNS:
            value = row.get(col)
            if isinstance(value, str) and value.strip() and col != "expected_result":
                try:
                    json.loads(value)
                except ValueError:
                    problems.append(f"{col} is not valid JSON")
        if isinstance(row.get("expected_result"), str) and row["expected_result"].strip().startswith(("[", "{")):
            try:
                json.loads(row["expected_result"])
            except ValueError:
                problems.append("expected_result is not valid JSON")
    else:
        if not str(row.get("label") or "").strip():
            problems.append("label is empty")
        elif label_score(row["label"]) is None:
            problems.append(f"label '{row['label']}' must be pass, partial, fail or a score 0-1")
        if not (row.get("evaluator") or row.get("stage")):
            problems.append("evaluator (or stage) is empty")
    return problems


def label_score(label: Any) -> Optional[float]:
    text = str(label or "").strip().lower()
    named = {"pass": 1.0, "correct": 1.0, "yes": 1.0, "partial": 0.5, "partially_correct": 0.5,
             "fail": 0.0, "incorrect": 0.0, "no": 0.0}
    if text in named:
        return named[text]
    try:
        value = float(text)
    except ValueError:
        return None
    if 1 < value <= 5:
        return (value - 1) / 4
    return value if 0 <= value <= 1 else None


def normalise_rows(rows: List[Dict[str, Any]], kind: str, existing_ids: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """Typed values (lists, booleans, JSON), stable ids, active flag."""
    used = set(existing_ids)
    out = []
    counter = 1
    for r in rows:
        row = {k: v for k, v in r.items() if v not in (None, "")}
        for col in list(row):
            if col in LIST_COLUMNS | BOOL_COLUMNS | JSON_COLUMNS:
                row[col] = normalise_column(col, row[col])
        if "expected_route" in row:
            row["expected_route"] = [p.strip().upper() for p in str(row["expected_route"]).replace(";", ",").split(",") if p.strip()]
            if len(row["expected_route"]) == 1:
                row["expected_route"] = row["expected_route"][0]
        rid = str(row.get("id") or "").strip()
        if not rid or rid in used:
            while f"{'R' if kind == 'test' else 'C'}{counter}" in used:
                counter += 1
            rid = f"{'R' if kind == 'test' else 'C'}{counter}"
        used.add(rid)
        row["id"] = rid
        row.setdefault("active", True)
        out.append(row)
    return out


# ------------------------------------------------------------ PII scan

def pii_scan(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from app.services.guardrails.detectors import pii
    findings = []
    for row in rows:
        for col, value in row.items():
            if col in ("id", "active", "reference_snapshot") or value is None:
                continue
            text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
            for f in pii.detect(text):
                findings.append({"row": row.get("id"), "column": col, "type": f.label})
    return findings


def mask_pii(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    from app.services.guardrails.detectors import pii
    from app.services.guardrails.masking import mask_text

    def mask(value):
        if isinstance(value, str):
            found = pii.detect(value)
            return mask_text(value, found) if found else value
        if isinstance(value, list):
            return [mask(v) for v in value]
        if isinstance(value, dict):
            return {k: mask(v) for k, v in value.items()}
        return value

    return [{k: (v if k in ("id", "active") else mask(v)) for k, v in r.items()} for r in rows]


# ------------------------------------------------------------ versions

def save_version(dataset, rows: List[Dict[str, Any]], *, source: str, note: str = "", user_id: Optional[int] = None,
                 params: Optional[Dict[str, Any]] = None):
    from app import db
    from app.models.evaluation import EvalDatasetVersion
    if len(rows) > MAX_ROWS:
        raise DatasetError(f"{len(rows)} rows; at most {MAX_ROWS} per version.")
    ids = [r.get("id") for r in rows]
    if len(ids) != len(set(ids)):
        raise DatasetError("Row ids must be unique.")
    dataset.current_version = (dataset.current_version or 0) + 1
    version = EvalDatasetVersion(dataset_id=dataset.id, version=dataset.current_version, rows=rows,
                                 params=params if params is not None else (dataset.params or {}),
                                 row_count=len(rows), source=source, note=note[:300], created_by=user_id)
    db.session.add(version)
    db.session.commit()
    return version


def get_version(dataset_id: int, version: Optional[int] = None):
    from app.models.evaluation import EvalDatasetVersion
    q = EvalDatasetVersion.query.filter_by(dataset_id=dataset_id)
    if version:
        return q.filter_by(version=int(version)).first()
    return q.order_by(EvalDatasetVersion.version.desc()).first()


def select_rows(rows: List[Dict[str, Any]], *, tags: Iterable[str] = (), ids: Iterable[str] = (),
                include_retired: bool = False) -> List[Dict[str, Any]]:
    tags = {t.casefold() for t in tags if t}
    ids = {str(i) for i in ids if i}
    out = []
    for r in rows:
        if not include_retired and r.get("active") is False:
            continue
        if ids and str(r.get("id")) not in ids:
            continue
        if tags and not tags & {str(t).casefold() for t in r.get("tags") or []}:
            continue
        out.append(r)
    return out


_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def render(text: Optional[str], params: Dict[str, Any]) -> Optional[str]:
    if text is None:
        return None
    for _ in range(3):
        new = _PLACEHOLDER.sub(lambda m: str(params[m.group(1)]) if m.group(1) in params else m.group(0), text)
        if new == text:
            break
        text = new
    return text


def row_params(row: Dict[str, Any], dataset_params: Dict[str, Any]) -> Dict[str, Any]:
    own = row.get("params") if isinstance(row.get("params"), dict) else {}
    return {**(dataset_params or {}), **own}


# ------------------------------------------------------------ imports

ROUTE_FOR_BANK_SOURCE = {"DB": "DB", "DOC": "FILES", "XLSX": "SPREADSHEET", "API": "API"}


def from_question_bank(domain: str) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Rows from regression/question_bank/<domain>.yaml, with the stored
    reference snapshots, ready to save as a dataset."""
    from regression.bank import BANK_DIR, load_bank
    from regression.reference import load_snapshot
    import yaml

    raw = yaml.safe_load((BANK_DIR / f"{domain}.yaml").read_text(encoding="utf-8"))
    params = dict(raw.get("params") or {})
    bank = load_bank(domain)
    rows = []
    for q in bank.questions:
        routes = sorted({ROUTE_FOR_BANK_SOURCE.get(s, "DB") for s in q.sources}) or ["DB"]
        row = {"id": q.id, "question": q.question, "tags": [domain, q.category],
               "expected_route": routes[0] if len(routes) == 1 else "MULTI",
               "expected_logic": q.expected_logic or None, "reference_sql": q.reference_sql,
               "compare": q.compare or None, "expected_facts": q.expected_facts or None}
        if q.category == "refusal":
            row["expected_refusal"] = True
        tables = sorted({t for t in re.findall(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", q.reference_sql or "", re.I)})
        if tables:
            row["expected_tables"] = tables
        snap = load_snapshot(domain, q.id) if q.reference_sql else None
        if snap is not None:
            row["reference_snapshot"] = {"columns": snap.columns, "rows": snap.rows[:MAX_SNAPSHOT_ROWS],
                                         "row_count": snap.row_count, "taken_at": None, "source": "regression/expected"}
        rows.append({k: v for k, v in row.items() if v not in (None, "", [])})
    return rows, params


def from_query_logs(scope, *, since: Optional[str] = None, until: Optional[str] = None, route: Optional[str] = None,
                    feedback: Optional[str] = None, guardrail_findings: bool = False, limit: int = 200) -> List[Dict[str, Any]]:
    """Candidate rows from the company's Query Logs (thumbs-down first),
    with their recorded outputs as candidate expected values."""
    from app.models.guardrail_event import GuardrailEvent
    from app.models.query_log import QueryLog

    q = QueryLog.query.filter(QueryLog.run_type == "Q")
    if scope.company_code:
        q = q.filter(QueryLog.company_code == scope.company_code)
    else:
        q = q.filter(QueryLog.user_id == int(scope.key.split(":", 1)[1]))
    if since:
        q = q.filter(QueryLog.created_at >= datetime.fromisoformat(since))
    if until:
        q = q.filter(QueryLog.created_at <= datetime.fromisoformat(until))
    if route:
        q = q.filter(QueryLog.router_decision == route.upper())
    if feedback in ("like", "dislike"):
        q = q.filter(QueryLog.feedback_type == feedback)
    if guardrail_findings:
        codes = {e.query_code for e in GuardrailEvent.query.filter(GuardrailEvent.scope_key == scope.key,
                                                                   GuardrailEvent.query_code.isnot(None)).all()}
        q = q.filter(QueryLog.query_code.in_(codes or {"-"}))
    logs = q.order_by(QueryLog.created_at.desc()).limit(min(int(limit), MAX_ROWS)).all()
    logs.sort(key=lambda l: (0 if l.feedback_type == "dislike" else 1 if l.feedback_type is None else 2))
    rows = []
    for log in logs:
        row = {"id": log.query_code, "question": log.question, "tags": ["query_log"] + ([log.feedback_type] if log.feedback_type else []),
               "expected_route": log.router_decision, "expected_answer": log.answer,
               "query_code": log.query_code, "feedback": log.feedback_type, "remarks": log.remarks,
               "asked_at": log.created_at.isoformat() if log.created_at else None}
        if log.router_decision == "DB" and log.main_query:
            row["reference_sql"] = log.main_query
        rows.append({k: v for k, v in row.items() if v not in (None, "", [])})
    return rows


def from_trace(trace: Dict[str, Any]) -> Dict[str, Any]:
    """A test case pre-filled from a simulator trace, for the admin to correct."""
    st = trace.get("stages") or {}
    final = st.get("final_answer") or {}
    row = {"question": trace.get("question"), "params": trace.get("params") or None, "tags": ["simulator"],
           "expected_route": trace.get("route"),
           "expected_tables": (st.get("query_sense") or {}).get("tables") or (st.get("sheet_plan") or {}).get("tables"),
           "reference_sql": (st.get("sql_generator") or {}).get("sql"),
           "expected_documents": (st.get("doc_retrieval") or {}).get("documents"),
           "expected_answer": final.get("answer"),
           "expected_tool": (st.get("tool_call") or {}).get("tool"),
           "expected_guardrail_action": (st.get("input_guardrails") or {}).get("action")}
    if final.get("columns"):
        row["expected_result"] = {"columns": final["columns"], "rows": (final.get("rows") or [])[:MAX_SNAPSHOT_ROWS]}
    return {k: v for k, v in row.items() if v not in (None, "", [])}


# ------------------------------------------------------------ reference snapshots

MAX_SNAPSHOT_ROWS = 5000


def snapshot(rows: List[Dict[str, Any]], *, user_id: int, connection_id: Optional[int], params: Dict[str, Any],
             only_ids: Iterable[str] = ()) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Runs each row's reference_sql read-only and stores the rows. Returns
    (new rows, report {"taken", "failed": [...], "drift": [...]})."""
    from regression.evaluator import _values_match

    from . import sql_runner

    only = {str(i) for i in only_ids if i}
    report = {"taken": 0, "failed": [], "drift": []}
    out = []
    for row in rows:
        row = dict(row)
        if row.get("reference_sql") and (not only or str(row.get("id")) in only):
            sql = render(row["reference_sql"], row_params(row, params))
            try:
                fresh = sql_runner.run(sql, user_id=user_id, connection_id=connection_id)
            except sql_runner.SqlRunError as e:
                report["failed"].append({"id": row.get("id"), "error": str(e)})
                out.append(row)
                continue
            old = row.get("reference_snapshot")
            if old and old.get("rows") is not None:
                same = (old.get("columns") == fresh["columns"] and len(old["rows"]) == fresh["row_count"]
                        and all(_values_match([r[i] for r in old["rows"]], [r[i] for r in fresh["rows"]], True, 1e-9)
                                for i in range(len(fresh["columns"]))))
                if not same:
                    report["drift"].append({"id": row.get("id"), "old_rows": len(old["rows"]), "new_rows": fresh["row_count"]})
            row["reference_snapshot"] = {"columns": fresh["columns"], "rows": fresh["rows"][:MAX_SNAPSHOT_ROWS],
                                         "row_count": fresh["row_count"], "truncated": fresh["truncated"],
                                         "taken_at": datetime.utcnow().isoformat() + "Z"}
            row.pop("drift", None)
            report["taken"] += 1
        out.append(row)
    return out, report


def drift_check(rows: List[Dict[str, Any]], *, user_id: int, connection_id: Optional[int],
                params: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Re-runs reference SQL without saving; lists rows whose snapshot no
    longer matches, so data changes aren't mistaken for answer errors."""
    _, report = snapshot([r for r in rows if r.get("reference_snapshot")], user_id=user_id,
                         connection_id=connection_id, params=params)
    return report["drift"] + [{"id": f["id"], "error": f["error"]} for f in report["failed"]]


# ------------------------------------------------------------ exports

def to_csv(rows: List[Dict[str, Any]], kind: str) -> bytes:
    cols = [c for c, _ in COLUMNS[kind]] + ["active"]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for r in rows:
        writer.writerow({c: (json.dumps(r[c], ensure_ascii=False, default=str) if isinstance(r.get(c), (list, dict))
                             else r.get(c, "")) for c in cols})
    return buf.getvalue().encode("utf-8-sig")
