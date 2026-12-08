"""Overview, schedules, CI tokens (+ the token-authenticated CI endpoints),
budget and retention."""
from datetime import datetime

from flask import jsonify, request

from app import db
from app.models.evaluation import EvalBudget, EvalCIToken, EvalRun, EvalSchedule
from app.services.evaluation import ci, overview, runner
from app.services.evaluation.access import AccessError

from . import bp
from ._common import ApiError, api, body, error, iso, log, owned


@bp.get("/overview")
@api
def get_overview(scope):
    return jsonify(overview.build(scope))


# ------------------------------------------------------------ schedules

def _schedule_public(s):
    return {"id": s.id, "name": s.name, "run_template": s.run_template, "frequency": s.frequency,
            "weekday": s.weekday, "hour_utc": s.hour_utc, "enabled": s.enabled, "next_run_at": iso(s.next_run_at),
            "last_run_id": s.last_run_id}


def _apply_schedule(scope, s, data):
    if data.get("run_template") is not None:
        runner.prepare(scope, data["run_template"])  # validates
        s.run_template = data["run_template"]
    if "name" in data:
        s.name = str(data.get("name") or "Scheduled run").strip()[:200]
    if data.get("frequency") in ("nightly", "weekly"):
        s.frequency = data["frequency"]
    if "weekday" in data:
        s.weekday = max(0, min(6, int(data["weekday"] or 0)))
    if "hour_utc" in data:
        s.hour_utc = max(0, min(23, int(data["hour_utc"] or 0)))
    if "enabled" in data:
        s.enabled = bool(data["enabled"])
    s.next_run_at = runner.next_run_at(s)


@bp.get("/schedules")
@api
def list_schedules(scope):
    rows = EvalSchedule.query.filter_by(scope_key=scope.key).order_by(EvalSchedule.id).all()
    return jsonify({"schedules": [_schedule_public(s) for s in rows]})


@bp.post("/schedules")
@api
def create_schedule(scope):
    data = body()
    if not data.get("run_template"):
        raise ApiError("A schedule needs run settings.")
    s = EvalSchedule(scope_key=scope.key, name="Scheduled run", run_template={}, created_by=scope.user.id)
    _apply_schedule(scope, s, data)
    db.session.add(s)
    db.session.commit()
    log(scope, "schedule.create", "schedule", s.id, frequency=s.frequency)
    return jsonify({"schedule": _schedule_public(s)}), 201


@bp.put("/schedules/<int:schedule_id>")
@api
def update_schedule(scope, schedule_id):
    s = owned(EvalSchedule, scope, schedule_id)
    _apply_schedule(scope, s, body())
    db.session.commit()
    log(scope, "schedule.update", "schedule", s.id)
    return jsonify({"schedule": _schedule_public(s)})


@bp.delete("/schedules/<int:schedule_id>")
@api
def delete_schedule(scope, schedule_id):
    s = owned(EvalSchedule, scope, schedule_id)
    db.session.delete(s)
    db.session.commit()
    log(scope, "schedule.delete", "schedule", schedule_id)
    return jsonify({"status": "ok"})


# ------------------------------------------------------------ CI tokens

@bp.get("/ci-tokens")
@api
def list_tokens(scope):
    rows = EvalCIToken.query.filter_by(scope_key=scope.key).order_by(EvalCIToken.id.desc()).all()
    return jsonify({"tokens": [ci.public(t) for t in rows]})


@bp.post("/ci-tokens")
@api
def create_token(scope):
    row, token = ci.create(scope, body().get("name") or "CI")
    log(scope, "ci_token.create", "ci_token", row.id, name=row.name)
    return jsonify({"token": token, "info": ci.public(row),
                    "note": "Copy the token now; it is not shown again."}), 201


@bp.delete("/ci-tokens/<int:token_id>")
@api
def revoke_token(scope, token_id):
    row = owned(EvalCIToken, scope, token_id)
    row.revoked = True
    db.session.commit()
    log(scope, "ci_token.revoke", "ci_token", row.id)
    return jsonify({"status": "ok"})


def _ci_scope():
    header = request.headers.get("Authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else request.headers.get("X-Eval-Token")
    row = ci.verify(token)
    if row is None:
        return None
    try:
        return ci.scope_of(row)
    except AccessError:
        return None


@bp.post("/ci/runs")
def ci_start():
    """Starts a run from a CI pipeline. Body: the same settings as the
    Runs tab, or {"schedule_id": n} to reuse a schedule's settings."""
    scope = _ci_scope()
    if scope is None:
        return error("Invalid or revoked token.", 401)
    data = request.get_json(silent=True) or {}
    if data.get("schedule_id"):
        s = EvalSchedule.query.filter_by(id=int(data["schedule_id"]), scope_key=scope.key).first()
        if s is None:
            return error("Schedule not found.", 404)
        data = dict(s.run_template)
    try:
        run = runner.create(scope, data, trigger="ci")
    except ValueError as e:
        return error(str(e), 400)
    log(scope, "run.start", "run", run.id, trigger="ci")
    runner.start(run.id)
    return jsonify({"run_id": run.id, "status": run.status, "estimate": run.estimate}), 201


@bp.get("/ci/runs/<int:run_id>")
def ci_status(run_id):
    """Poll until finished; "result" is pass or fail by the suite's rules."""
    scope = _ci_scope()
    if scope is None:
        return error("Invalid or revoked token.", 401)
    run = EvalRun.query.filter_by(id=run_id, scope_key=scope.key).first()
    if run is None:
        return error("Run not found.", 404)
    status = runner.public_status(run)
    finished = status in ("completed", "stopped", "failed", "cancelled", "interrupted")
    result = None
    if finished:
        result = "pass" if run.passed else "fail"
    return jsonify({"run_id": run.id, "status": status, "finished": finished, "result": result,
                    "pass_rate": (run.summary or {}).get("pass_rate"), "done": run.done_items,
                    "total": run.total_items, "spent_usd": run.spent_usd})


# ------------------------------------------------------------ budget

@bp.get("/budget")
@api
def get_budget(scope):
    b = runner.budget_for(scope.key)
    return jsonify({"monthly_usd": b.monthly_usd if b else None, "retention_days": b.retention_days if b else 180,
                    "month_spend_usd": round(runner.month_spend(scope.key), 4), "editable": scope.superadmin})


@bp.put("/budget")
@api
def set_budget(scope):
    if not scope.superadmin:
        raise ApiError("Only a superadmin can set evaluation budgets.", 403)
    data = body()
    b = runner.budget_for(scope.key) or EvalBudget(scope_key=scope.key)
    m = data.get("monthly_usd")
    b.monthly_usd = float(m) if m not in (None, "") else None
    if b.monthly_usd is not None and b.monthly_usd < 0:
        raise ApiError("The budget can't be negative.")
    b.retention_days = max(7, min(3650, int(data.get("retention_days") or 180)))
    b.updated_by = scope.user.id
    b.updated_at = datetime.utcnow()
    db.session.add(b)
    db.session.commit()
    log(scope, "budget.update", "budget", scope.key, monthly_usd=b.monthly_usd, retention_days=b.retention_days)
    return jsonify({"status": "ok"})


