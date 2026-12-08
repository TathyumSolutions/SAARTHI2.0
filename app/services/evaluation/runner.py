"""Batch runs: a dataset version x a suite version x up to four model
configurations x 1-5 repetitions, in the background.

Before a run starts it gets an estimate of LLM calls, cost and time. A
per-run budget, the company's monthly evaluation budget and a concurrency
limit (default 4) apply. A run can be paused, cancelled and resumed (the
remaining items, or only the ones that errored). Every run records what it
used - dataset, suite and evaluator versions, model per step, judge model,
guardrail policy version, application commit, times and who started it -
so "re-run with the same settings" reproduces it.
"""
from __future__ import annotations

import os
import subprocess
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from . import datasets, engine, scoring, simulator, suites

MAX_CONFIGS = 4
MAX_REPETITIONS = 5
MAX_CONCURRENCY = 8
STALE_AFTER = timedelta(minutes=10)
# Typical cost per question when there is no history yet (cloud model).
DEFAULT_PIPELINE = {"calls": 6, "cost": 0.004, "seconds": 15.0}
DEFAULT_JUDGE_CALL = {"cost": 0.0015, "seconds": 3.0}

_active: Dict[int, threading.Thread] = {}
_lock = threading.Lock()


class RunError(ValueError):
    pass


# ------------------------------------------------------------ helpers

def app_commit() -> Optional[str]:
    commit = os.getenv("GIT_COMMIT") or os.getenv("SOURCE_COMMIT")
    if commit:
        return commit[:40]
    try:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                              timeout=3).stdout.strip()[:40] or None
    except Exception:
        return None


def month_spend(scope_key: str) -> float:
    """Evaluation spend this calendar month: every LLM call logged under
    evaluation.* for the company (simulator, batch runs and judges)."""
    from sqlalchemy import func

    from app import db
    from app.models.llm_call_log import LLMCallLog
    start = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = db.session.query(func.coalesce(func.sum(LLMCallLog.cost), 0.0)).filter(
        LLMCallLog.purpose.like("evaluation.%"), LLMCallLog.created_at >= start)
    if scope_key.startswith("user:"):
        q = q.filter(LLMCallLog.user_id == int(scope_key.split(":", 1)[1]))
    else:
        q = q.filter(LLMCallLog.company_code == scope_key)
    return float(q.scalar() or 0.0)


def budget_for(scope_key: str):
    from app.models.evaluation import EvalBudget
    return EvalBudget.query.filter_by(scope_key=scope_key).first()


def _history(scope_key: str) -> Dict[str, float]:
    from app.models.evaluation import EvalResult, EvalRun
    rows = (EvalResult.query.join(EvalRun, EvalRun.id == EvalResult.run_id)
            .filter(EvalRun.scope_key == scope_key, EvalResult.status != "ERROR")
            .order_by(EvalResult.id.desc()).limit(200).all())
    if len(rows) < 5:
        return {}
    n = len(rows)
    return {"cost": sum(r.cost_usd for r in rows) / n, "judge_cost": sum(r.judge_cost_usd for r in rows) / n,
            "seconds": sum(r.duration_ms for r in rows) / n / 1000,
            "calls": sum(int((((r.trace or {}).get("stages") or {}).get("end_to_end") or {}).get("llm_call_count") or 0)
                         for r in rows) / n}


def estimate(scope_key: str, *, n_rows: int, items: List[Dict[str, Any]], n_configs: int, repetitions: int,
             concurrency: int) -> Dict[str, Any]:
    n_items = n_rows * n_configs * repetitions
    hist = _history(scope_key)
    llm_items = [i for i in items if i["evaluator"]["family"] == "llm"]
    judge_calls = sum(3 if (i.get("severity") or i["evaluator"].get("severity")) == "critical"
                      and (i["evaluator"].get("params") or {}).get("majority") else 1 for i in llm_items)
    per_q_cost = hist.get("cost", DEFAULT_PIPELINE["cost"])
    per_q_judge = hist.get("judge_cost", judge_calls * DEFAULT_JUDGE_CALL["cost"])
    per_q_seconds = hist.get("seconds", DEFAULT_PIPELINE["seconds"] + (DEFAULT_JUDGE_CALL["seconds"] if llm_items else 0))
    pipeline_calls = n_items * (hist.get("calls") or DEFAULT_PIPELINE["calls"])
    return {
        "items": n_items, "questions": n_rows, "configs": n_configs, "repetitions": repetitions,
        "llm_calls": int(pipeline_calls + n_items * judge_calls),
        "pipeline_calls": int(pipeline_calls), "judge_calls": int(n_items * judge_calls),
        "cost_usd": round(n_items * (per_q_cost + per_q_judge), 4),
        "minutes": round(n_items * per_q_seconds / max(1, concurrency) / 60, 1),
        "basis": "this company's recent runs" if hist else "typical figures for a cloud model (no history yet)",
    }


# ------------------------------------------------------------ create

def prepare(scope, data: Dict[str, Any]) -> Dict[str, Any]:
    """Validates run settings; returns everything create() and the estimate need."""
    from app.models.evaluation import EvalDataset, EvalSuite

    ds = EvalDataset.query.filter_by(id=int(data.get("dataset_id") or 0), scope_key=scope.key).first()
    suite = EvalSuite.query.filter_by(id=int(data.get("suite_id") or 0), scope_key=scope.key).first()
    if ds is None or ds.kind != "test":
        raise RunError("Choose a test dataset.")
    if suite is None:
        raise RunError("Choose a suite.")
    version = datasets.get_version(ds.id, data.get("dataset_version"))
    if version is None:
        raise RunError("The dataset has no saved rows yet.")
    row_filter = {"tags": [t for t in data.get("tags") or [] if t], "ids": [i for i in data.get("ids") or [] if i]}
    rows = datasets.select_rows(version.rows or [], **row_filter)
    if not rows:
        raise RunError("No active rows match the filter.")
    configs = [simulator.clean_config(c) for c in (data.get("configs") or [])][:MAX_CONFIGS]
    if not configs:
        raise RunError("Add at least one model configuration.")
    reps = max(1, min(MAX_REPETITIONS, int(data.get("repetitions") or 1)))
    conc = max(1, min(MAX_CONCURRENCY, int(data.get("concurrency") or 4)))
    suite_version = int(data.get("suite_version") or suite.version)
    cfg = suites.config_at(suite, suite_version)
    items, ev_versions = suites.resolve_items(cfg, data.get("evaluator_versions"))
    if not items:
        raise RunError("The suite has no evaluators.")
    budget = data.get("budget_usd")
    budget = float(budget) if budget not in (None, "") else None
    est = estimate(scope.key, n_rows=len(rows), items=items, n_configs=len(configs), repetitions=reps, concurrency=conc)
    judge_model = (data.get("judge_model") or "").strip() or None
    unjudged = [i["evaluator"]["name"] for i in items if i["evaluator"]["family"] == "llm"
                and not judge_model and not (i["evaluator"].get("params") or {}).get("judge_model")]
    est["warnings"] = ([f"No judge model is chosen, so {len(unjudged)} LLM evaluator(s) will report an error "
                        f"({', '.join(unjudged[:3])}{'…' if len(unjudged) > 3 else ''})."] if unjudged else [])
    tested = {c["model_name"].split("://")[-1].lower() for c in configs}
    if judge_model and judge_model.split("://")[-1].lower() in tested:
        est["warnings"].append("The judge model is also being tested; a stronger, different model is recommended.")
    return {"dataset": ds, "version": version, "suite": suite, "suite_version": suite_version, "suite_cfg": cfg,
            "items": items, "evaluator_versions": ev_versions, "rows": rows, "row_filter": row_filter,
            "configs": configs, "repetitions": reps, "concurrency": conc, "budget_usd": budget, "estimate": est,
            "judge_model": judge_model,
            "use_gates": bool(data.get("use_gates")), "name": str(data.get("name") or "").strip()[:200]}


def _step_models(config: Dict[str, Any], user_id: int) -> Dict[str, str]:
    """The model each Data Bridge step will run on, for the record."""
    from app.services.model_selection_service import get_model_for_step
    steps = ("query_simplifier", "query_sense", "query_validator", "sql_generator", "query_formatter",
             "data_insight_generator", "data_visualizer")
    out = {}
    for step in steps:
        try:
            out[step] = (config.get("step_models") or {}).get(step) or get_model_for_step(
                step, requested_main_model=config["model_name"], user_id=user_id) or config["model_name"]
        except Exception:
            out[step] = (config.get("step_models") or {}).get(step) or config["model_name"]
    return out


def create(scope, data: Dict[str, Any], *, trigger: str = "manual"):
    from app import db
    from app.models.evaluation import EvalRun
    from app.services.guardrails.policy import policy_version

    from .access import pipeline_user

    p = prepare(scope, data)
    budget_row = budget_for(scope.key)
    if budget_row and budget_row.monthly_usd is not None:
        left = budget_row.monthly_usd - month_spend(scope.key)
        if left <= 0:
            raise RunError(f"This company's monthly evaluation budget (${budget_row.monthly_usd:.2f}) is used up.")
    run_user = pipeline_user(scope)
    versions = {
        "dataset": {"id": p["dataset"].id, "name": p["dataset"].name, "version": p["version"].version},
        "suite": {"id": p["suite"].id, "name": p["suite"].name, "version": p["suite_version"]},
        "evaluators": p["evaluator_versions"],
        "configs": [{**c, "resolved_step_models": _step_models(c, run_user.id)} for c in p["configs"]],
        "judge_model": p["judge_model"],
        "guardrail_policy_version": policy_version(scope.key),
        "app_commit": app_commit(),
        "started_by": scope.user.email, "ran_as_user_id": run_user.id,
        "scope": {"key": scope.key, "company_code": scope.company_code},
    }
    run = EvalRun(scope_key=scope.key, name=p["name"] or f"{p['dataset'].name} × {p['suite'].name}",
                  dataset_id=p["dataset"].id, dataset_version=p["version"].version, suite_id=p["suite"].id,
                  suite_version=p["suite_version"], row_filter=p["row_filter"], configs=p["configs"],
                  repetitions=p["repetitions"], concurrency=p["concurrency"], budget_usd=p["budget_usd"],
                  use_gates=p["use_gates"], status="queued", total_items=len(p["rows"]) * len(p["configs"]) * p["repetitions"],
                  estimate=p["estimate"], versions=versions, trigger=trigger, created_by=scope.user.id,
                  judge_model=p["judge_model"])
    db.session.add(run)
    db.session.commit()
    return run


def rerun(scope, run):
    """Same settings, same pinned versions."""
    data = {"dataset_id": run.dataset_id, "dataset_version": run.dataset_version, "suite_id": run.suite_id,
            "suite_version": run.suite_version, "evaluator_versions": (run.versions or {}).get("evaluators"),
            "tags": (run.row_filter or {}).get("tags"), "ids": (run.row_filter or {}).get("ids"),
            "configs": run.configs, "repetitions": run.repetitions, "concurrency": run.concurrency,
            "budget_usd": run.budget_usd, "judge_model": run.judge_model, "use_gates": run.use_gates,
            "name": f"{run.name} (re-run)"}
    return create(scope, data)


# ------------------------------------------------------------ execution

def start(run_id: int) -> None:
    """Processes the run in a background thread of this process."""
    from flask import current_app
    app = current_app._get_current_object()
    with _lock:
        thread = _active.get(run_id)
        if thread is not None and thread.is_alive():
            return
        thread = threading.Thread(target=_thread_main, args=(app, run_id), name=f"eval-run-{run_id}", daemon=True)
        _active[run_id] = thread
    thread.start()


def _thread_main(app, run_id: int) -> None:
    with app.app_context():
        try:
            process(run_id)
        except Exception as e:  # never leave a run stuck in "running"
            from app import db
            from app.models.evaluation import EvalRun
            db.session.rollback()
            run = db.session.get(EvalRun, run_id)
            if run is not None:
                run.status, run.error, run.finished_at = "failed", f"{type(e).__name__}: {str(e)[:500]}", datetime.utcnow()
                db.session.commit()
        finally:
            from app import db
            db.session.remove()
            with _lock:
                _active.pop(run_id, None)


def _scope_of(run):
    from app.models.user import User

    from .access import Scope, is_superadmin
    user = User.query.get(run.created_by)
    if user is None:
        raise RunError("The user who started this run no longer exists.")
    own = user.company_code or f"user:{user.id}"
    return Scope(run.scope_key, (run.versions or {}).get("scope", {}).get("company_code"), user,
                 is_superadmin(user), own != run.scope_key)


def _examples_fn(scope_key: str):
    """Few-shot examples for LLM evaluators from calibration datasets whose
    rows name the evaluator (by id, built-in key or name)."""
    from .calibration import examples_for
    cache: Dict[Any, list] = {}

    def fn(ev):
        if not (ev.get("params") or {}).get("few_shot"):
            return None
        key = ev.get("id")
        if key not in cache:
            cache[key] = examples_for(scope_key, ev)
        return cache[key]
    return fn


def _todo(run, rows) -> List[Tuple[Dict[str, Any], int, int]]:
    from app.models.evaluation import EvalResult
    done = {(r.row_id, r.config_index, r.repetition) for r in
            EvalResult.query.with_entities(EvalResult.row_id, EvalResult.config_index, EvalResult.repetition)
            .filter_by(run_id=run.id).all()}
    out = []
    for rep in range(1, run.repetitions + 1):
        for ci in range(len(run.configs)):
            for row in rows:
                if (str(row["id"]), ci, rep) not in done:
                    out.append((row, ci, rep))
    return out


def process(run_id: int) -> None:
    from flask import current_app

    from app import db
    from app.models.evaluation import EvalResult, EvalRun

    run = db.session.get(EvalRun, run_id)
    if run is None or run.status in ("completed", "cancelled"):
        return
    scope = _scope_of(run)
    version = datasets.get_version(run.dataset_id, run.dataset_version)
    from app.models.evaluation import EvalDataset, EvalSuite
    ds = db.session.get(EvalDataset, run.dataset_id)
    suite = db.session.get(EvalSuite, run.suite_id)
    cfg = suites.config_at(suite, run.suite_version)
    items, _ = suites.resolve_items(cfg, (run.versions or {}).get("evaluators"))
    rows = datasets.select_rows(version.rows or [], **(run.row_filter or {}))
    ds_params = {**(ds.params or {}), **(version.params or {})}
    todo = _todo(run, rows)
    run.status, run.started_at, run.heartbeat_at = "running", run.started_at or datetime.utcnow(), datetime.utcnow()
    run.error = None
    db.session.commit()

    app = current_app._get_current_object()
    ectx_args = dict(company_code=scope.company_code, user_id=scope.user.id, judge_model=run.judge_model)
    examples = _examples_fn(scope.key)
    budget_row = budget_for(scope.key)
    month_left = (budget_row.monthly_usd - month_spend(scope.key)) if budget_row and budget_row.monthly_usd is not None else None

    def work(item):
        row, ci, rep = item
        with app.app_context():
            try:
                ectx = engine.EvalContext(**ectx_args, examples=examples)
                remaining = None if run_budget is None else max(0.0, run_budget - spent[0])
                res = simulator.run_question(scope, question=None, row=row, dataset_params=ds_params,
                                             config=run.configs[ci], items=items, ectx=ectx,
                                             suite_rules=cfg.get("rules"), gates=cfg.get("gates") if run.use_gates else None,
                                             budget_usd=remaining)
                return item, res, None
            except Exception as e:
                return item, None, f"{type(e).__name__}: {str(e)[:500]}"
            finally:
                db.session.remove()

    run_budget = run.budget_usd
    if month_left is not None:
        run_budget = month_left if run_budget is None else min(run_budget, month_left)
    spent = [float(run.spent_usd or 0.0)]
    avg_cost = [None]
    n_costed = [0]
    stop_reason = None
    pending = set()
    queue = list(todo)
    with ThreadPoolExecutor(max_workers=max(1, run.concurrency)) as pool:
        while queue or pending:
            db.session.refresh(run)
            if run.status in ("paused", "cancelled"):
                queue = []
            while queue and len(pending) < run.concurrency and run.status == "running":
                if run_budget is not None:
                    projected = spent[0] + (avg_cost[0] or 0.0) * (len(pending) + 1)
                    if spent[0] >= run_budget or (avg_cost[0] and projected > run_budget):
                        stop_reason = (f"Stopped before exceeding the budget (${run_budget:.2f}); "
                                       f"${spent[0]:.4f} spent.")
                        queue = []
                        break
                pending.add(pool.submit(work, queue.pop(0)))
            if not pending:
                break
            finished, pending = wait(pending, timeout=30, return_when=FIRST_COMPLETED)
            for fut in finished:
                (row, ci, rep), res, err = fut.result()
                trace = (res or {}).get("trace") or {}
                sc = (res or {}).get("score") or {}
                pipeline_cost = float(trace.get("cost_usd") or 0.0)
                judge_cost = float((res or {}).get("judge_cost_usd") or 0.0)
                cost = pipeline_cost + judge_cost
                spent[0] += cost
                n_costed[0] += 1
                avg_cost[0] = cost if avg_cost[0] is None else avg_cost[0] + (cost - avg_cost[0]) / n_costed[0]
                db.session.add(EvalResult(
                    run_id=run.id, row_id=str(row["id"]), config_index=ci, repetition=rep,
                    question=trace.get("question") or row.get("question"), tags=list(row.get("tags") or []),
                    route=trace.get("route"), status=sc.get("status") or "ERROR", score=sc.get("score"),
                    passed=sc.get("passed"), reason=(sc.get("reason") or err or "")[:300],
                    stage_scores=sc.get("stage_scores") or {}, verdicts=(res or {}).get("verdicts") or [],
                    trace=trace or None, tokens=int(trace.get("tokens") or 0), cost_usd=round(pipeline_cost, 6),
                    judge_cost_usd=round(judge_cost, 6), duration_ms=int(trace.get("duration_ms") or 0),
                    error=err or trace.get("error")))
                run.done_items = (run.done_items or 0) + 1
            run.spent_usd = round(spent[0], 6)
            run.heartbeat_at = datetime.utcnow()
            db.session.commit()

    db.session.refresh(run)
    finish(run, stop_reason)


def finish(run, stop_reason: Optional[str] = None) -> None:
    from app import db
    from app.models.evaluation import EvalResult, EvalSuite
    results = EvalResult.query.filter_by(run_id=run.id).all()
    suite = db.session.get(EvalSuite, run.suite_id)
    rules = suites.config_at(suite, run.suite_version).get("rules") if suite else None
    summary = scoring.summarise_run([result_summary(r) for r in results], rules)
    run.summary = summary
    run.done_items = len(results)
    run.passed = summary["passed"] if results else None
    if run.status == "running":
        if stop_reason:
            run.status, run.error = "stopped", stop_reason
        else:
            run.status = "completed"
        run.finished_at = datetime.utcnow()
    elif run.status == "cancelled":
        run.finished_at = run.finished_at or datetime.utcnow()
    db.session.commit()


def result_summary(r) -> Dict[str, Any]:
    return {"status": r.status, "score": r.score, "passed": r.passed, "verdicts": r.verdicts,
            "stage_scores": r.stage_scores, "cost_usd": (r.cost_usd or 0) + (r.judge_cost_usd or 0),
            "duration_ms": r.duration_ms, "config_index": r.config_index, "row_id": r.row_id,
            "repetition": r.repetition, "reason": r.reason}


def set_status(run, action: str) -> None:
    from app import db
    from app.models.evaluation import EvalResult
    if action == "pause":
        if run.status not in ("running", "queued"):
            raise RunError("Only a queued or running run can be paused.")
        run.status = "paused"
    elif action == "cancel":
        if run.status in ("completed", "cancelled"):
            raise RunError("This run has already finished.")
        run.status = "cancelled"
        run.finished_at = datetime.utcnow()
    elif action in ("resume", "resume_errors"):
        if run.status not in ("paused", "stopped", "failed", "completed", "interrupted") and not is_stale(run):
            raise RunError("Only a paused, stopped or finished run can be resumed.")
        if action == "resume_errors":
            EvalResult.query.filter_by(run_id=run.id, status="ERROR").delete()
        run.status, run.finished_at, run.error = "queued", None, None
    else:
        raise RunError("Unknown action.")
    db.session.commit()


def is_stale(run) -> bool:
    """A run marked running whose worker stopped reporting (e.g. the server
    restarted)."""
    return run.status == "running" and (run.heartbeat_at is None or datetime.utcnow() - run.heartbeat_at > STALE_AFTER)


def public_status(run) -> str:
    return "interrupted" if is_stale(run) else run.status


# ------------------------------------------------------------ schedules

def next_run_at(schedule, after: Optional[datetime] = None) -> datetime:
    after = after or datetime.utcnow()
    candidate = after.replace(minute=0, second=0, microsecond=0, hour=schedule.hour_utc)
    if candidate <= after:
        candidate += timedelta(days=1)
    if schedule.frequency == "weekly":
        while candidate.weekday() != (schedule.weekday or 0):
            candidate += timedelta(days=1)
    return candidate


def run_due_schedules(now: Optional[datetime] = None) -> List[int]:
    """Creates and runs (in this process, one after another) every enabled
    schedule whose time has come. Called by `flask run-due-evaluations`."""
    from app import db
    from app.models.evaluation import EvalSchedule
    from app.models.user import User

    from .access import resolve

    now = now or datetime.utcnow()
    started = []
    for sch in EvalSchedule.query.filter(EvalSchedule.enabled.is_(True), EvalSchedule.next_run_at <= now).all():
        sch.next_run_at = next_run_at(sch, now)  # claim it first
        db.session.commit()
        user = User.query.get(sch.created_by)
        try:
            scope = resolve(user, sch.scope_key)
            run = create(scope, dict(sch.run_template or {}), trigger="schedule")
        except Exception as e:
            print(f"⚠️ [EVAL] schedule {sch.id} could not start: {e}")
            continue
        sch.last_run_id = run.id
        db.session.commit()
        process(run.id)
        started.append(run.id)
    return started


# ------------------------------------------------------------ retention

def purge_old(scope_key: str) -> int:
    """Deletes run results older than the company's retention (180 days by default)."""
    from app import db
    from app.models.evaluation import EvalResult, EvalRun
    row = budget_for(scope_key)
    days = row.retention_days if row and row.retention_days else 180
    cutoff = datetime.utcnow() - timedelta(days=days)
    old = [r.id for r in EvalRun.query.filter(EvalRun.scope_key == scope_key, EvalRun.created_at < cutoff).all()]
    if not old:
        return 0
    EvalResult.query.filter(EvalResult.run_id.in_(old)).delete(synchronize_session=False)
    EvalRun.query.filter(EvalRun.id.in_(old)).delete(synchronize_session=False)
    db.session.commit()
    return len(old)
