"""Batch runs: estimate, start, follow, pause / cancel / resume, re-run with
the same settings, results, exports and compare."""
import io

from flask import jsonify, request, send_file

from app.models.evaluation import EvalResult, EvalRun
from app.services.evaluation import compare as compare_mod
from app.services.evaluation import exports, runner

from . import bp
from ._common import ApiError, api, body, iso, log, owned


def run_public(r, full=False):
    out = {"id": r.id, "name": r.name, "status": runner.public_status(r), "passed": r.passed,
           "dataset_id": r.dataset_id, "dataset_version": r.dataset_version, "suite_id": r.suite_id,
           "suite_version": r.suite_version, "configs": r.configs, "repetitions": r.repetitions,
           "concurrency": r.concurrency, "budget_usd": r.budget_usd, "spent_usd": r.spent_usd,
           "total": r.total_items, "done": r.done_items, "trigger": r.trigger, "judge_model": r.judge_model,
           "use_gates": r.use_gates, "error": r.error, "created_at": iso(r.created_at),
           "started_at": iso(r.started_at), "finished_at": iso(r.finished_at),
           "pass_rate": (r.summary or {}).get("pass_rate")}
    if full:
        out.update({"summary": r.summary, "estimate": r.estimate, "versions": r.versions, "row_filter": r.row_filter})
    return out


def result_public(x, trace=False):
    out = {"id": x.id, "row_id": x.row_id, "config_index": x.config_index, "repetition": x.repetition,
           "question": x.question, "tags": x.tags, "route": x.route, "status": x.status, "score": x.score,
           "passed": x.passed, "reason": x.reason, "stage_scores": x.stage_scores, "tokens": x.tokens,
           "cost_usd": x.cost_usd, "judge_cost_usd": x.judge_cost_usd, "duration_ms": x.duration_ms,
           "error": x.error}
    if trace:
        out.update({"verdicts": x.verdicts, "trace": x.trace})
    return out


@bp.post("/runs/estimate")
@api
def estimate_run(scope):
    p = runner.prepare(scope, body())
    budget = runner.budget_for(scope.key)
    est = dict(p["estimate"])
    if budget and budget.monthly_usd is not None:
        est["month_left_usd"] = round(budget.monthly_usd - runner.month_spend(scope.key), 4)
    return jsonify({"estimate": est})


@bp.post("/runs")
@api
def start_run(scope):
    run = runner.create(scope, body())
    log(scope, "run.start", "run", run.id, items=run.total_items, estimate=run.estimate)
    runner.start(run.id)
    return jsonify({"run": run_public(run, full=True)}), 201


@bp.get("/runs")
@api
def list_runs(scope):
    q = EvalRun.query.filter_by(scope_key=scope.key)
    if request.args.get("suite_id", type=int):
        q = q.filter_by(suite_id=request.args.get("suite_id", type=int))
    rows = q.order_by(EvalRun.id.desc()).limit(min(200, request.args.get("limit", 50, type=int))).all()
    return jsonify({"runs": [run_public(r) for r in rows]})


@bp.get("/runs/<int:run_id>")
@api
def get_run(scope, run_id):
    return jsonify({"run": run_public(owned(EvalRun, scope, run_id), full=True)})


@bp.get("/runs/<int:run_id>/results")
@api
def run_results(scope, run_id):
    run = owned(EvalRun, scope, run_id)
    q = EvalResult.query.filter_by(run_id=run.id)
    if request.args.get("status"):
        q = q.filter(EvalResult.status.in_(request.args.get("status").upper().split(",")))
    if request.args.get("config") not in (None, ""):
        q = q.filter_by(config_index=request.args.get("config", type=int))
    if request.args.get("stage_failed"):
        stage = request.args.get("stage_failed")
        rows = [x for x in q.order_by(EvalResult.id).all()
                if any(v.get("stage") == stage and v.get("status") == "fail" for v in x.verdicts or [])]
    else:
        rows = q.order_by(EvalResult.id).all()
    page = max(1, request.args.get("page", 1, type=int))
    size = min(200, request.args.get("size", 50, type=int))
    return jsonify({"total": len(rows), "page": page,
                    "results": [result_public(x) for x in rows[(page - 1) * size: page * size]]})


@bp.get("/runs/<int:run_id>/results/<int:result_id>")
@api
def run_result(scope, run_id, result_id):
    run = owned(EvalRun, scope, run_id)
    x = EvalResult.query.filter_by(id=result_id, run_id=run.id).first()
    if x is None:
        raise ApiError("Result not found.", 404)
    return jsonify({"result": result_public(x, trace=True)})


@bp.post("/runs/<int:run_id>/<any(pause, cancel, resume, resume_errors):action>")
@api
def run_action(scope, run_id, action):
    run = owned(EvalRun, scope, run_id)
    if runner.is_stale(run) and action in ("resume", "resume_errors"):
        run.status = "interrupted"
    runner.set_status(run, action)
    if action in ("resume", "resume_errors"):
        runner.start(run.id)
    log(scope, f"run.{action}", "run", run.id)
    return jsonify({"run": run_public(run)})


@bp.post("/runs/<int:run_id>/rerun")
@api
def rerun(scope, run_id):
    old = owned(EvalRun, scope, run_id)
    run = runner.rerun(scope, old)
    log(scope, "run.rerun", "run", run.id, source=old.id)
    runner.start(run.id)
    return jsonify({"run": run_public(run, full=True)}), 201


@bp.get("/runs/<int:run_id>/export")
@api
def export_run(scope, run_id):
    run = owned(EvalRun, scope, run_id)
    results = EvalResult.query.filter_by(run_id=run.id).order_by(EvalResult.id).all()
    fmt = request.args.get("format", "json")
    name = f"evaluation_run_{run.id}"
    if fmt == "xlsx":
        return send_file(io.BytesIO(exports.to_xlsx(run, results)), as_attachment=True, download_name=f"{name}.xlsx",
                         mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    if fmt == "pdf":
        return send_file(io.BytesIO(exports.to_pdf(run, results)), as_attachment=True, download_name=f"{name}.pdf",
                         mimetype="application/pdf")
    return send_file(io.BytesIO(exports.to_json(run, results)), as_attachment=True, download_name=f"{name}.json",
                     mimetype="application/json")


@bp.get("/runs/compare")
@api
def compare_runs(scope):
    a = owned(EvalRun, scope, request.args.get("a", type=int) or 0)
    b = owned(EvalRun, scope, request.args.get("b", type=int) or 0)
    ra = EvalResult.query.filter_by(run_id=a.id).all()
    rb = ra if a.id == b.id else EvalResult.query.filter_by(run_id=b.id).all()
    return jsonify(compare_mod.compare(a, ra, b, rb, config_a=request.args.get("config_a", type=int),
                                       config_b=request.args.get("config_b", type=int)))
