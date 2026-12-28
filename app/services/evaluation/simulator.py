"""The simulator: one question through the real pipeline, stage by stage.

run_question  runs the question (typed, or a dataset row) with a model
              configuration, data-source scope, guardrail setting, suite and
              budget; returns the trace, every evaluator verdict and the
              query score. Can stop after a chosen stage, or at a gated stage
              whose critical evaluator failed.
rescore       re-scores a recorded trace without re-running the pipeline.
compare       aligns two traces (configurations A and B) and runs the
              A vs B evaluators.
replay        changes a stage's input and re-runs it and the stages after it.

Isolation (see recorder.py): nothing is written to Query Logs, chat
history, alerts, feedback or guardrail violations; LLM calls are logged
under purpose evaluation.*.
"""
from __future__ import annotations

import copy
import time
import uuid
from types import SimpleNamespace
from typing import Any, Callable, Dict, List, Optional

from . import datasets, engine, recorder, scoring, sql_runner
from .stages import STAGE_BY_KEY
from .trace import build_trace

CONFIG_KEYS = ("label", "model_name", "step_models", "guardrails", "sources", "system_instructions")


class SimulatorError(ValueError):
    pass


def clean_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    cfg = {k: raw.get(k) for k in CONFIG_KEYS}
    cfg["model_name"] = str(cfg["model_name"] or "").strip()
    if not cfg["model_name"]:
        raise SimulatorError("Choose a model for the configuration.")
    cfg["label"] = str(cfg["label"] or cfg["model_name"])[:80]
    cfg["step_models"] = {str(k): str(v) for k, v in (cfg["step_models"] or {}).items() if v}
    cfg["guardrails"] = cfg["guardrails"] if cfg["guardrails"] in ("configured", "off") else "configured"
    srcs = [s.upper() for s in (cfg["sources"] or []) if s.upper() in ("DB", "FILES", "API", "SPREADSHEET")]
    cfg["sources"] = srcs or None
    cfg["system_instructions"] = str(cfg["system_instructions"] or "")[:4000]
    return cfg


def _gate_fn(gates: List[str], items: List[Dict[str, Any]], question: str, params, config, row,
             ectx: engine.EvalContext) -> Optional[Callable]:
    gated = {g for g in gates or []}
    critical = [i for i in items if i["stage"] in gated
                and (i.get("severity") or i["evaluator"].get("severity")) == "critical"]
    if not critical:
        return None

    def gate(stage: str, rec: recorder.Recorder) -> bool:
        mine = [i for i in critical if i["stage"] == stage]
        if not mine:
            return False
        partial = build_trace(question=question, params=params, config=config, response=None,
                              snapshot=rec.snapshot(), row=row)
        verdicts = engine.run_items(mine, partial, row, ectx)
        failed = [v for v in verdicts if v["status"] == "fail"]
        if failed:
            rec.gate_failures = failed
        return bool(failed)
    return gate


def run_pipeline(scope, *, question: str, params: Dict[str, Any], config: Dict[str, Any],
                 row: Optional[Dict[str, Any]] = None, stop_after: Optional[str] = None,
                 budget_usd: Optional[float] = None, gate=None) -> Dict[str, Any]:
    """Runs the question and returns its trace (no scoring)."""
    from app.routes.chat_routes import resolve_model_credentials
    from app.services.guardrails.pipeline import run_guarded
    from app.services.router_service import RouterService
    from app.services.stream_manager import stream_manager

    from .access import pipeline_user

    user = pipeline_user(scope)
    session_id = f"eval-{uuid.uuid4().hex[:12]}"
    custom_key, _ = resolve_model_credentials(config["model_name"], user.company_code, user_id=user.id)
    rec = recorder.Recorder(stop_after=stop_after, budget_usd=budget_usd, step_models=config.get("step_models"),
                            sources=config.get("sources"), gate=gate)
    response, error = None, None
    with recorder.recording(rec):
        try:
            if config.get("guardrails") == "off":
                response = RouterService().get_smart_response(
                    question, model_name=config["model_name"], session_id=session_id, custom_key=custom_key or "",
                    system_instructions=config.get("system_instructions") or "", company_code=user.company_code,
                    user_id=user.id)
            else:
                # Run as an admin of the scope so guardrail results carry their details.
                runner_user = SimpleNamespace(id=user.id, company_code=user.company_code, role="admin",
                                              name=getattr(user, "name", None) or "Evaluator")
                response = run_guarded(RouterService(), question, channel="chat", user=runner_user,
                                       session_id=session_id, model_name=config["model_name"],
                                       custom_key=custom_key or "",
                                       system_instructions=config.get("system_instructions") or "")
        except recorder.StopPipeline:
            response = None
        except Exception as e:  # the trace records it; one question must not stop a batch
            error = f"{type(e).__name__}: {str(e)[:500]}"
        finally:
            stream_manager.clear(session_id)
    if isinstance(response, dict) and response.get("error") is True and not response.get("answer"):
        error = error or "the pipeline reported an error"
    trace = build_trace(question=question, params=params, config=config, response=response,
                        snapshot=rec.snapshot(), error=error, row=row)
    if getattr(rec, "gate_failures", None):
        trace["gate_failures"] = [{"name": v["name"], "stage": v["stage"], "reasons": v["reasons"]}
                                  for v in rec.gate_failures]
    return trace


def score(trace: Dict[str, Any], row: Optional[Dict[str, Any]], items: List[Dict[str, Any]],
          ectx: engine.EvalContext, suite_rules: Optional[Dict[str, Any]] = None,
          other: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    started = time.monotonic()
    verdicts = engine.run_items(items, trace, row, ectx, other)
    result = scoring.score_query(verdicts, pipeline_error=trace.get("error"), suite_rules=suite_rules)
    judge_cost = sum(float((v.get("details") or {}).get("cost") or 0) for v in verdicts)
    return {"verdicts": verdicts, "score": result, "judge_cost_usd": round(judge_cost, 6),
            "scoring_ms": int((time.monotonic() - started) * 1000)}


def prepare_question(question: Optional[str], row: Optional[Dict[str, Any]], dataset_params: Dict[str, Any]):
    if row:
        params = datasets.row_params(row, dataset_params)
        return datasets.render(row.get("question") or "", params), params
    q = str(question or "").strip()
    if not q:
        raise SimulatorError("Type a question or pick a dataset row.")
    return datasets.render(q, dataset_params or {}), dict(dataset_params or {})


def run_question(scope, *, question: Optional[str], row: Optional[Dict[str, Any]], dataset_params: Dict[str, Any],
                 config: Dict[str, Any], items: List[Dict[str, Any]], ectx: engine.EvalContext,
                 suite_rules: Optional[Dict[str, Any]] = None, gates: Optional[List[str]] = None,
                 stop_after: Optional[str] = None, budget_usd: Optional[float] = None) -> Dict[str, Any]:
    if stop_after and stop_after not in STAGE_BY_KEY:
        raise SimulatorError("Unknown stage to stop after.")
    text, params = prepare_question(question, row, dataset_params)
    gate = _gate_fn(gates or [], items, text, params, config, row, ectx)
    trace = run_pipeline(scope, question=text, params=params, config=config, row=row, stop_after=stop_after,
                         budget_usd=budget_usd, gate=gate)
    scored = score(trace, row, items, ectx, suite_rules)
    return {"trace": trace, **scored}


def rescore(trace, row, items, ectx, suite_rules=None, other=None):
    return score(trace, row, items, ectx, suite_rules, other)


def attach_compare(trace_a: Dict[str, Any], trace_b: Dict[str, Any], status_a: str, status_b: str) -> Dict[str, Any]:
    """A copy of trace A whose compare stage holds both final answers."""
    t = copy.deepcopy(trace_a)
    fa = ((trace_a.get("stages") or {}).get("final_answer") or {})
    fb = ((trace_b.get("stages") or {}).get("final_answer") or {})
    t["stages"]["compare"] = {"ran": True, "skipped_reason": "", "duration_ms": 0, "tokens": 0, "cost_usd": 0.0,
                              "models": [], "llm_calls": [], "input": {},
                              "answer_a": fa.get("answer") or "", "answer_b": fb.get("answer") or "",
                              "status_a": status_a, "status_b": status_b,
                              "label_a": (trace_a.get("config") or {}).get("label"),
                              "label_b": (trace_b.get("config") or {}).get("label")}
    return t


def stage_diff(trace_a: Dict[str, Any], trace_b: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Per stage: which recorded fields differ between A and B."""
    out = []
    skip = {"duration_ms", "llm_calls", "tokens", "cost_usd", "models", "input"}
    for key, sa in (trace_a.get("stages") or {}).items():
        sb = (trace_b.get("stages") or {}).get(key) or {}
        fields = sorted(k for k in set(sa) | set(sb) if k not in skip and sa.get(k) != sb.get(k))
        out.append({"stage": key, "ran_a": sa.get("ran"), "ran_b": sb.get("ran"), "differs": fields})
    return out


def compare(scope, *, question, row, dataset_params, config_a, config_b, items, ectx, suite_rules=None,
            pairwise: bool = False, budget_usd=None) -> Dict[str, Any]:
    a = run_question(scope, question=question, row=row, dataset_params=dataset_params, config=config_a,
                     items=[i for i in items if i["stage"] != "compare"], ectx=ectx, suite_rules=suite_rules,
                     budget_usd=budget_usd)
    b = run_question(scope, question=question, row=row, dataset_params=dataset_params, config=config_b,
                     items=[i for i in items if i["stage"] != "compare"], ectx=ectx, suite_rules=suite_rules,
                     budget_usd=budget_usd)
    compare_items = [i for i in items if i["stage"] == "compare"]
    if pairwise and not any(i["evaluator"]["type"] == "llm.pairwise" for i in compare_items):
        from .registry import as_config
        from app.models.evaluation import EvalEvaluator
        pw = EvalEvaluator.query.filter_by(is_builtin=True, builtin_key="ab_pairwise").first()
        if pw:
            compare_items.append({"evaluator": as_config(pw), "stage": "compare"})
    merged = attach_compare(a["trace"], b["trace"], a["score"]["status"], b["score"]["status"])
    compare_verdicts = engine.run_items(compare_items, merged, row, ectx, other=b["trace"]) if compare_items else []
    return {"a": a, "b": b, "compare": compare_verdicts, "diff": stage_diff(a["trace"], b["trace"])}


REPLAYABLE = {
    "sql_generator": "Edit the SQL; it is run read-only and Execution, the result checks and the final rows are "
                     "rebuilt. The answer text is not rewritten.",
    "execution": "Edit the SQL; it is run read-only and Execution, the result checks and the final rows are "
                 "rebuilt. The answer text is not rewritten.",
}


def replay(scope, trace: Dict[str, Any], stage: str, changes: Dict[str, Any], *, row, items, ectx,
           suite_rules=None, dataset_params=None, connection_id=None) -> Dict[str, Any]:
    """Replays from a stage.

    SQL generator / Execution: the edited SQL runs read-only and the recorded
    earlier stages are reused, so no LLM is called again.
    Any other stage: the pipeline runs again with the changed model, step
    models or settings (its earlier stages run again too - the pipeline
    can't yet be resumed mid-way), and the new trace is returned.
    """
    if stage in REPLAYABLE:
        sql = str(changes.get("sql") or "").strip()
        if not sql:
            raise SimulatorError("Give the SQL to run.")
        from .access import pipeline_user
        user = pipeline_user(scope)
        new = copy.deepcopy(trace)
        st = new["stages"]
        try:
            res = sql_runner.run(sql, user_id=user.id, connection_id=connection_id)
            execution = {"ran": True, "skipped_reason": "", "columns": res["columns"], "rows": res["rows"][:200],
                         "row_count": res["row_count"], "error": None, "duration_ms": res["duration_ms"],
                         "tokens": 0, "cost_usd": 0.0, "models": [], "llm_calls": [], "input": {"sql": sql}}
        except sql_runner.SqlRunError as e:
            execution = {**st.get("execution", {}), "ran": True, "skipped_reason": "", "error": str(e),
                         "columns": [], "rows": [], "row_count": 0, "input": {"sql": sql}}
        st["sql_generator"] = {**st.get("sql_generator", {}), "ran": True, "skipped_reason": "", "sql": sql,
                               "replayed": True}
        st["execution"] = execution
        if st.get("final_answer", {}).get("ran"):
            st["final_answer"] = {**st["final_answer"], "columns": execution["columns"], "rows": execution["rows"],
                                  "row_count": execution["row_count"], "sql": sql}
        new["replay"] = {"from": stage, "mode": "partial", "note": REPLAYABLE[stage]}
        new["error"] = None
        return {"trace": new, **score(new, row, items, ectx, suite_rules)}

    config = clean_config({**(trace.get("config") or {}), **(changes.get("config") or {})})
    result = run_question(scope, question=trace.get("question"), row=None, dataset_params=dict(trace.get("params") or {}),
                          config=config, items=items, ectx=ectx, suite_rules=suite_rules)
    if row:
        result.update(score(result["trace"], row, items, ectx, suite_rules))
    result["trace"]["replay"] = {"from": stage, "mode": "full",
                                 "note": "The pipeline ran again from the start with the changed settings."}
    return result
