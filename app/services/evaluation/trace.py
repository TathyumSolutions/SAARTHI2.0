"""Turns one pipeline run into a stage-by-stage trace.

Inputs: the router's response dict, the Recorder snapshot (Data Bridge
node outputs, lane results, routing and combiner events, every LLM call)
and the run settings. Output: a JSON-safe dict

    {"question", "params", "config", "route", "status", "error", "stopped",
     "duration_ms", "tokens", "cost_usd",
     "stages": {<stage key>: {"ran", "skipped_reason", "duration_ms", "tokens",
                              "cost_usd", "models", "llm_calls", "input",
                              <recorded fields...>}},
     "final": {...}}

Evaluators read "<stage>.<field>" from it (see fields.py). Secrets are
redacted everywhere in the trace before it is stored or shown.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from .stages import ROUTE_LANES, STAGE_BY_KEY, STAGES, stage_for_purpose

TRACE_VERSION = 1
MAX_TRACE_ROWS = 200
ROUTE_FOR_TOOL = {"query_database": "DB", "search_documents": "FILES", "call_external_api": "API",
                  "query_spreadsheet_data": "SPREADSHEET", "answer_general_knowledge_tool": "GENERAL",
                  "check_data_source_status": "GENERAL"}
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}|(?<![\w:]):([a-z_][a-z0-9_]*)\b")


# ------------------------------------------------------------ helpers

def _redact(value: Any) -> Any:
    """Secrets out of every string in the trace (API keys, tokens, passwords)."""
    from app.services.guardrails.detectors import secrets as secret_detector

    if isinstance(value, str):
        if not value:
            return value
        findings = secret_detector.detect(value)
        return secret_detector.redact(value, findings) if findings else value
    if isinstance(value, dict):
        return {k: _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _rows(table: Any) -> tuple:
    """(columns, rows as lists) from a list of dicts or {columns, rows}."""
    if isinstance(table, dict) and "rows" in table:
        cols = list(table.get("columns") or [])
        return cols, [list(r) if isinstance(r, (list, tuple)) else [r] for r in table.get("rows") or []]
    if isinstance(table, list) and table and isinstance(table[0], dict):
        cols = list(table[0].keys())
        return cols, [[r.get(c) for c in cols] for r in table if isinstance(r, dict)]
    return [], []


def _json_obj(text: Any) -> Any:
    if isinstance(text, (dict, list)):
        return text
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _empty_stage(key: str, reason: str = "") -> Dict[str, Any]:
    return {"ran": False, "skipped_reason": reason, "duration_ms": None, "tokens": 0, "cost_usd": 0.0,
            "models": [], "llm_calls": [], "input": {}}


def _ran(stage: Dict[str, Any], **fields) -> Dict[str, Any]:
    stage["ran"] = True
    stage["skipped_reason"] = ""
    stage.update(fields)
    return stage


def _last_node(nodes: List[dict], name: str) -> Optional[dict]:
    found = [n for n in nodes if n["node"] == name]
    return found[-1] if found else None


def _nodes(nodes: List[dict], name: str) -> List[dict]:
    return [n for n in nodes if n["node"] == name]


def _track(tracks: List[dict], tool: str) -> Optional[dict]:
    for t in tracks:
        if t["tool"] == tool:
            return t
    return None


def unfilled_placeholders(text: str) -> List[str]:
    return sorted({a or b for a, b in _PLACEHOLDER.findall(text or "")})


# ------------------------------------------------------------ build

def build_trace(*, question: str, params: Dict[str, Any], config: Dict[str, Any], response: Optional[dict],
                snapshot: Dict[str, Any], error: Optional[str] = None, row: Optional[dict] = None) -> Dict[str, Any]:
    response = response or {}
    nodes, tracks, events = snapshot.get("nodes", []), snapshot.get("tracks", []), snapshot.get("events", [])
    calls = snapshot.get("llm_calls", [])
    stages: Dict[str, Dict[str, Any]] = {s["key"]: _empty_stage(s["key"], "did not run") for s in STAGES}

    route = response.get("router_decision")
    routing_event = next((e for e in events if e.get("stage") == "tools_selected"), None)
    if not route and routing_event:
        names = [c.get("name") for c in routing_event.get("tool_calls") or []]
        route = "MULTI" if len(names) > 1 else ROUTE_FOR_TOOL.get(names[0], "GENERAL") if names else "GENERAL"
    route = route or ("GENERAL" if response else None)

    # Question
    _ran(stages["question"], input={"question": question}, question=question, params=params or {},
         length=len(question or ""), unfilled_placeholders=unfilled_placeholders(question), duration_ms=0)

    # Input / output guardrails
    guard = response.get("guardrails") or {}
    checks = guard.get("checks") or []
    for key, stage_name in (("input_guardrails", "input"), ("output_guardrails", "output")):
        mine = [c for c in checks if c.get("stage") == stage_name]
        if config.get("guardrails") == "off":
            stages[key]["skipped_reason"] = "guardrails switched off for this run"
            continue
        if not guard:
            stages[key]["skipped_reason"] = "guardrails are off for this company"
            continue
        from app.services.guardrails.findings import strongest
        action = strongest([c.get("action") or "allow" for c in mine])
        findings = [f for c in mine for f in (c.get("findings") or [])]
        extra = {"status": guard.get("status"), "badge": guard.get("show_badge"),
                 "unverified_figures": guard.get("unverified_figures") or []} if stage_name == "output" else {}
        _ran(stages[key], checks=mine, action=action, findings=findings, mode=guard.get("mode"), **extra)

    # Routing
    if routing_event:
        tool_calls = routing_event.get("tool_calls") or []
        hinted = {}
        for c in tool_calls:
            args = c.get("args") or {}
            for k in ("tables", "table_names", "hint_tables", "document_codes", "documents", "tool_name"):
                if args.get(k):
                    hinted.setdefault(k, args[k])
        _ran(stages["routing"], input={"question": question}, route=route,
             tools=[c.get("name") for c in tool_calls],
             sub_questions=[(c.get("args") or {}).get("question") for c in tool_calls if (c.get("args") or {}).get("question")],
             hinted_sources=hinted, duration_ms=routing_event.get("at_ms"))
    elif response:
        _ran(stages["routing"], route=route, tools=[], sub_questions=[], hinted_sources={},
             note="answered without the router model (heuristic or reused answer)")

    # Database lane: Data Bridge nodes
    db_track = _track(tracks, "query_database")
    simp = _last_node(nodes, "simplifier")
    if simp:
        _ran(stages["query_simplifier"], input={"question": (db_track or {}).get("args", {}).get("question") or question},
             original=(db_track or {}).get("args", {}).get("question") or question,
             simplified=simp["output"].get("simplified_query"), duration_ms=simp["duration_ms"],
             error=simp.get("error") or simp["output"].get("error"))
    qs = _last_node(nodes, "query_sense")
    if qs:
        plan = qs["output"].get("query_sense_output") or {}
        _ran(stages["query_sense"], input={"question": stages["query_simplifier"].get("simplified") or question},
             plan=plan, tables=plan.get("tables") or [], columns=plan.get("columns") or [],
             joins=plan.get("joins") or [], filters=plan.get("filters") or [],
             aggregations=plan.get("aggregations") or [], assumptions=plan.get("assumption_note") or "",
             duration_ms=qs["duration_ms"], error=qs.get("error"))
    validator_runs = _nodes(nodes, "validator")
    if validator_runs:
        first = validator_runs[0]
        result = first["output"].get("validation_result") or {}
        _ran(stages["query_validator"], input={"plan": stages["query_sense"].get("plan")}, result=result,
             valid=(result.get("status") == "passed") if result else None,
             issues=result.get("issues") or result.get("errors") or ([result.get("message")] if result.get("message") and result.get("status") != "passed" else []),
             duration_ms=first["duration_ms"])
    gens = _nodes(nodes, "sql_generator")
    if gens:
        last = gens[-1]
        sql_checks = [v["output"].get("sql_validation") for v in validator_runs[1:] if v["output"].get("sql_validation")]
        _ran(stages["sql_generator"], input={"plan": stages["query_sense"].get("plan")},
             sql=last["output"].get("generated_sql") or response.get("sql"), retries=max(0, len(gens) - 1),
             validation=sql_checks[-1] if sql_checks else None,
             duration_ms=sum(g["duration_ms"] for g in gens), error=last.get("error"))
    fmt = _last_node(nodes, "query_formatter")
    if fmt:
        out = fmt["output"]
        results = out.get("query_results") or {}
        data = out.get("data") if out.get("data") is not None else results.get("data")
        cols, rows = _rows(data or [])
        cols = out.get("columns") or cols
        err = out.get("error") or (results.get("message") if results.get("status") == "error" else None)
        _ran(stages["execution"], input={"sql": stages["sql_generator"].get("sql")}, columns=cols,
             rows=rows[:MAX_TRACE_ROWS], row_count=out.get("row_count") if out.get("row_count") is not None else len(rows),
             error=err, duration_ms=fmt["duration_ms"])
    ins, viz = _last_node(nodes, "insight_generator"), _last_node(nodes, "visualizer")
    if ins or viz:
        _ran(stages["insights"], input={"rows": stages["execution"].get("row_count")},
             insights=(ins or {}).get("output", {}).get("insights") or response.get("insights") or [],
             chart=response.get("chart") or ((viz or {}).get("output", {}).get("visualizations") or [None])[0] or {},
             format=response.get("format"),
             duration_ms=(ins or {}).get("duration_ms", 0) + (viz or {}).get("duration_ms", 0))

    # Documents lane
    doc_track = _track(tracks, "search_documents")
    if doc_track:
        res = doc_track["result"] or {}
        documents = [s.split("<")[0] for s in res.get("sources") or []]
        _ran(stages["doc_retrieval"], input={"question": doc_track["args"].get("question") or question},
             chunks=res.get("grounding_context") or [], documents=documents)
        _ran(stages["doc_answer"], input={"chunks": len(res.get("grounding_context") or [])},
             answer=res.get("answer"), documents=documents, duration_ms=doc_track["duration_ms"])

    # API lane
    api_track = _track(tracks, "call_external_api")
    if api_track:
        res = api_track["result"] or {}
        call = res.get("tool_call") or {}
        _ran(stages["tool_call"], input={"question": api_track["args"].get("question") or question},
             tool=call.get("tool_name"), method=call.get("method"), url=call.get("url"),
             parameters=call.get("params") or call.get("parameters") or {},
             status_code=call.get("status_code"), error=bool(res.get("error")), duration_ms=api_track["duration_ms"])
        _ran(stages["api_answer"], input={"tool": call.get("tool_name")}, payload=res.get("grounding_context"),
             answer=res.get("answer"))

    # Spreadsheet lane
    sheet_track = _track(tracks, "query_spreadsheet_data")
    if sheet_track:
        res = sheet_track["result"] or {}
        plan = _json_obj(res.get("main_query")) or {}
        tables = [s.split("<")[0] for s in res.get("sources") or []]
        filters = plan.get("filters") if isinstance(plan, dict) else []
        _ran(stages["sheet_plan"], input={"question": sheet_track["args"].get("question") or question},
             plan=plan, tables=tables, filters=filters or [])
        cols, rows = _rows(res.get("table") or [])
        _ran(stages["sheet_result"], input={"plan": plan}, columns=cols, rows=rows[:MAX_TRACE_ROWS],
             row_count=len(rows), answer=res.get("answer"), duration_ms=sheet_track["duration_ms"])

    # Result combiner
    combined = next((e for e in events if e.get("stage") == "results_combined"), None)
    if combined:
        stats = combined.get("join_stats") or []
        matched = sum(int(s.get("matched") or 0) for s in stats)
        left = sum(int(s.get("left_rows") or 0) for s in stats)
        _ran(stages["combiner"], input={"tracks": combined.get("tracks")}, tracks=combined.get("tracks") or [],
             join_stats=stats, match_rate=(matched / left) if left else None, totals=combined.get("totals") or {},
             notes=combined.get("merge_notes") or [], plan=combined.get("combine_plan"))

    # Final answer
    if response:
        cols, rows = _rows(response.get("table") or [])
        data_text = "\n".join(str(c) for c in (response.get("grounding_context") or [])[:20]) if isinstance(
            response.get("grounding_context"), list) else str(response.get("grounding_context") or "")
        _ran(stages["final_answer"], input={"route": route}, answer=response.get("answer") or "",
             columns=cols, rows=rows[:MAX_TRACE_ROWS], row_count=len(rows),
             sources=response.get("sources") or [], format=response.get("format"),
             sql=response.get("sql"), chart=response.get("chart") or {}, insights=response.get("insights") or [],
             data_text=data_text[:8000])

    # LLM calls -> stages
    for c in calls:
        key = stage_for_purpose(c.get("purpose"))
        st = stages.get(key)
        if st is None:
            continue
        st["llm_calls"].append(c)
        st["tokens"] += int(c.get("total_tokens") or 0)
        st["cost_usd"] += float(c.get("cost") or 0.0)
        if c.get("model") and c["model"] not in st["models"]:
            st["models"].append(c["model"])

    # Lanes the route never runs: "not applicable", not "did not run"
    lanes = ROUTE_LANES.get(route or "", set())
    for s in STAGES:
        st = stages[s["key"]]
        if not st["ran"] and s["lane"] in {"db", "docs", "api", "sheet"} and s["lane"] not in lanes:
            st["skipped_reason"] = f"not applicable: the {route or 'run'} route does not use this lane"
    if stages["combiner"]["ran"] is False and route != "MULTI":
        stages["combiner"]["skipped_reason"] = "only one lane ran"

    stopped = snapshot.get("stopped")
    if stopped:
        for s in STAGES:
            if not stages[s["key"]]["ran"] and s["key"] not in ("end_to_end", "compare"):
                stages[s["key"]]["skipped_reason"] = f"stopped after {STAGE_BY_KEY.get(stopped['after'], {}).get('name', stopped['after'])} ({stopped['reason'].replace('_', ' ')})"

    total_tokens = sum(int(c.get("total_tokens") or 0) for c in calls)
    total_cost = sum(float(c.get("cost") or 0.0) for c in calls)
    fallbacks = [c.get("purpose") for c in calls if str(c.get("purpose", "")).endswith(".fallback")]
    models = sorted({c.get("model") for c in calls if c.get("model")})
    timings = {k: v.get("duration_ms") for k, v in stages.items() if v["ran"] and v.get("duration_ms") is not None}
    retries = stages["sql_generator"].get("retries") or 0
    _ran(stages["end_to_end"], duration_ms=snapshot.get("duration_ms"), tokens=total_tokens, cost_usd=round(total_cost, 6),
         models=models, fallbacks=fallbacks, retries=retries, stage_timings=timings,
         llm_call_count=len(calls))
    stages["compare"]["skipped_reason"] = "compare runs two configurations"

    trace = {
        "version": TRACE_VERSION,
        "question": question, "params": params or {}, "config": config, "route": route,
        "row_id": (row or {}).get("id"),
        "error": error, "stopped": stopped,
        "duration_ms": snapshot.get("duration_ms"), "tokens": total_tokens, "cost_usd": round(total_cost, 6),
        "query_log": (snapshot.get("query_logs") or [None])[-1],
        "stages": stages,
    }
    return _redact(trace)
