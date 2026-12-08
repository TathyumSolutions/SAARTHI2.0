"""Runs evaluators against a trace (and its dataset row).

An evaluator here is a plain config dict, the shape stored on
EvalEvaluator / EvalEvaluatorVersion:

    {"id", "version", "builtin_key", "name", "family": "rule" | "llm", "type",
     "stages", "routes", "inputs": {variable: path}, "params",
     "pass_threshold", "partial_threshold", "severity", "weight"}

Input paths may use "{stage}" for the stage the evaluator is attached to,
e.g. "{stage}.duration_ms".
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

from . import judge as judge_mod
from .fields import MISSING, resolve, stage_ran
from .rules import RULE_TYPES
from .stages import STAGE_BY_KEY
from .verdict import ERROR, NA, SKIPPED, Verdict, error, from_score, na, skipped

ALWAYS_RUN_STAGES = {"question", "end_to_end", "compare"}


class EvalContext:
    """What a scoring pass shares: the judge model, who pays, few-shot examples."""

    def __init__(self, *, company_code: Optional[str] = None, user_id: Optional[int] = None,
                 judge_model: Optional[str] = None, use_cache: bool = True,
                 examples: Optional[Callable[[Dict[str, Any]], List[Dict[str, Any]]]] = None,
                 allow_llm: bool = True):
        self.company_code = company_code
        self.user_id = user_id
        self.judge_model = judge_model
        self.use_cache = use_cache
        self.examples = examples
        self.allow_llm = allow_llm


def _input_specs(ev: Dict[str, Any]) -> List[Dict[str, Any]]:
    if ev["family"] == "rule":
        return RULE_TYPES[ev["type"]]["inputs"]
    return judge_mod.TEMPLATES[ev["type"]]["inputs"]


def resolve_inputs(ev: Dict[str, Any], stage: str, trace: Dict[str, Any], row: Optional[Dict[str, Any]],
                   other: Optional[Dict[str, Any]] = None):
    """(values, missing_expected) - missing_expected names a required
    ground-truth input with no value, which skips the evaluator."""
    values, missing = {}, None
    mapping = ev.get("inputs") or {}
    for spec in _input_specs(ev):
        path = str(mapping.get(spec["name"]) or "").replace("{stage}", stage)
        value = resolve(path, trace, row, other) if path else MISSING
        if value is MISSING:
            if spec.get("required") and spec.get("expected") and missing is None:
                missing = path.split(".", 1)[-1] if path else spec["name"]
            value = None
        values[spec["name"]] = value
    return values, missing


def run_one(ev: Dict[str, Any], stage: str, trace: Dict[str, Any], row: Optional[Dict[str, Any]],
            ctx: EvalContext, other: Optional[Dict[str, Any]] = None) -> Verdict:
    routes = ev.get("routes") or []
    if routes and trace.get("route") not in routes:
        return na(f"not applicable to the {trace.get('route') or 'unknown'} route")
    if stage not in ALWAYS_RUN_STAGES and not stage_ran(trace, stage):
        reason = ((trace.get("stages") or {}).get(stage) or {}).get("skipped_reason") or "the stage did not run"
        return na(reason)
    if stage == "compare" and other is None:
        return na("needs a second run to compare with")
    try:
        values, missing = resolve_inputs(ev, stage, trace, row, other)
    except Exception as e:
        return error(f"could not read inputs: {e}")
    if missing:
        return skipped(f"skipped: no expected value ({missing})")
    pt = float(ev.get("pass_threshold") if ev.get("pass_threshold") is not None else 1.0)
    part = ev.get("partial_threshold")
    part = float(part) if part not in (None, "") else None
    params = dict(ev.get("params") or {})

    if ev["family"] == "rule":
        spec = RULE_TYPES.get(ev["type"])
        if spec is None:
            return error(f"unknown rule type {ev['type']}")
        if ev["type"] == "expression":
            values["__resolve__"] = lambda path: resolve(path.replace("{stage}", stage), trace, row, other)
        try:
            out = spec["fn"](values, params)
        except Exception as e:
            return error(f"{type(e).__name__}: {str(e)[:300]}")
        if isinstance(out, Verdict):
            return out
        score, reasons, issues = out
        return from_score(score, pt, part, reasons, issues)

    if not ctx.allow_llm:
        return skipped("LLM evaluators are not run here")
    template = judge_mod.TEMPLATES.get(ev["type"])
    if template is None:
        return error(f"unknown LLM template {ev['type']}")
    model = params.get("judge_model") or ctx.judge_model
    if not model:
        return error("no judge model chosen (set one on the evaluator or the run)")
    votes = int(params.get("votes") or (3 if ev.get("severity") == "critical" and params.get("majority") else 1))
    examples = ctx.examples(ev) if ctx.examples else None
    try:
        verdict = judge_mod.run_judge(ev["type"], values, params, model_name=model, company_code=ctx.company_code,
                                      user_id=ctx.user_id, pass_threshold=pt, partial_threshold=part, votes=votes,
                                      examples=examples, use_cache=ctx.use_cache)
    except Exception as e:
        return error(f"judge failed: {type(e).__name__}: {str(e)[:300]}")
    tested = str((trace.get("config") or {}).get("model_name") or "")
    if tested and model and tested.split("://")[-1].lower() == str(model).split("://")[-1].lower():
        verdict.details["warning"] = "The judge is the model being tested; a stronger, different model is recommended."
    return verdict


def result_dict(ev: Dict[str, Any], stage: str, verdict: Verdict) -> Dict[str, Any]:
    return {
        "evaluator_id": ev.get("id"), "version": ev.get("version"), "key": ev.get("builtin_key"),
        "name": ev.get("name"), "family": ev["family"], "type": ev["type"], "stage": stage,
        "stage_name": STAGE_BY_KEY.get(stage, {}).get("name", stage),
        "severity": ev.get("severity") or "major", "weight": float(ev.get("weight") or 1.0),
        "status": verdict.status, "score": verdict.score, "reasons": verdict.reasons,
        "issues": verdict.issues, "details": verdict.details,
    }


def run_items(items: List[Dict[str, Any]], trace: Dict[str, Any], row: Optional[Dict[str, Any]], ctx: EvalContext,
              other: Optional[Dict[str, Any]] = None, parallel: int = 4) -> List[Dict[str, Any]]:
    """items: [{"evaluator": config, "stage", "weight"?, "severity"?}] - the
    suite's weight and severity override the evaluator's. LLM evaluators run
    in parallel; rule ones are instant."""
    from flask import current_app, has_app_context

    def one(item):
        ev = dict(item["evaluator"])
        if item.get("weight") is not None:
            ev["weight"] = item["weight"]
        if item.get("severity"):
            ev["severity"] = item["severity"]
        return result_dict(ev, item["stage"], run_one(ev, item["stage"], trace, row, ctx, other))

    rule_items = [i for i in items if i["evaluator"]["family"] == "rule"]
    llm_items = [i for i in items if i["evaluator"]["family"] != "rule"]
    results = [one(i) for i in rule_items]
    if llm_items:
        if parallel > 1 and len(llm_items) > 1 and has_app_context():
            app = current_app._get_current_object()

            def in_app(item):
                with app.app_context():
                    return one(item)
            with ThreadPoolExecutor(max_workers=min(parallel, len(llm_items))) as pool:
                results += list(pool.map(in_app, llm_items))
        else:
            results += [one(i) for i in llm_items]
    by_key = {(r["evaluator_id"], r["stage"], r["name"]): r for r in results}
    ordered = []
    for i in items:
        key = (i["evaluator"].get("id"), i["stage"], i["evaluator"].get("name"))
        if key in by_key:
            ordered.append(by_key.pop(key))
    ordered += list(by_key.values())
    return ordered


__all__ = ["EvalContext", "run_one", "run_items", "result_dict", "NA", "SKIPPED", "ERROR"]
