"""Evaluators: the built-in library plus the company's own; create, edit
(a new version each time), clone, archive, versions, try on a trace,
calibrate."""
from flask import jsonify, request

from app import db
from app.models.evaluation import EvalDataset, EvalEvaluator
from app.services.evaluation import calibration, engine, registry
from app.services.evaluation.access import can_edit_builtin

from . import bp
from ._common import ApiError, api, body, log, owned


def _get(scope, evaluator_id):
    row = registry.get_visible(scope.key, evaluator_id)
    if row is None:
        raise ApiError("Evaluator not found.", 404)
    return row


def _editable(scope, row):
    if row.is_builtin and not can_edit_builtin(scope):
        raise ApiError("Built-in evaluators can't be edited; clone one to change it.", 403)


@bp.get("/evaluators")
@api
def list_evaluators(scope):
    q = registry.visible_query(scope.key)
    stage, family = request.args.get("stage"), request.args.get("family")
    rows = q.order_by(EvalEvaluator.is_builtin.desc(), EvalEvaluator.name).all()
    out = [registry.public(r) for r in rows]
    if stage:
        out = [e for e in out if stage in e["stages"]]
    if family:
        out = [e for e in out if e["family"] == family]
    return jsonify({"evaluators": out})


@bp.get("/evaluators/<int:evaluator_id>")
@api
def get_evaluator(scope, evaluator_id):
    row = _get(scope, evaluator_id)
    return jsonify({"evaluator": registry.public(row), "versions": registry.versions(row),
                    "editable": not row.is_builtin or can_edit_builtin(scope)})


@bp.post("/evaluators")
@api
def create_evaluator(scope):
    row = registry.create(scope.key, body(), scope.user.id)
    log(scope, "evaluator.create", "evaluator", row.id, name=row.name)
    return jsonify({"evaluator": registry.public(row)}), 201


@bp.put("/evaluators/<int:evaluator_id>")
@api
def update_evaluator(scope, evaluator_id):
    row = _get(scope, evaluator_id)
    _editable(scope, row)
    data = body()
    before = row.version
    row = registry.update(row, data, scope.user.id, note=str(data.get("note") or ""))
    if row.version != before:
        log(scope, "evaluator.update", "evaluator", row.id, version=row.version)
    return jsonify({"evaluator": registry.public(row)})


@bp.post("/evaluators/<int:evaluator_id>/clone")
@api
def clone_evaluator(scope, evaluator_id):
    row = registry.clone(_get(scope, evaluator_id), scope.key, scope.user.id, body().get("name"))
    log(scope, "evaluator.clone", "evaluator", row.id, source=evaluator_id)
    return jsonify({"evaluator": registry.public(row)}), 201


@bp.delete("/evaluators/<int:evaluator_id>")
@api
def archive_evaluator(scope, evaluator_id):
    row = _get(scope, evaluator_id)
    if row.is_builtin:
        raise ApiError("Built-in evaluators can't be archived.", 403)
    row.archived = True
    db.session.commit()
    log(scope, "evaluator.archive", "evaluator", row.id)
    return jsonify({"status": "ok"})


@bp.post("/evaluators/try")
@api
def try_evaluator(scope):
    """Runs an evaluator (saved or a draft config) on a trace and row,
    without saving anything."""
    data = body()
    if data.get("evaluator_id"):
        ev = registry.as_config(_get(scope, data["evaluator_id"]))
    else:
        ev = {"id": None, "version": 0, "builtin_key": None, **registry.validate(data.get("config") or {})}
    stage = data.get("stage") or ev["stages"][0]
    trace = data.get("trace") or {"question": data.get("question") or "", "params": {}, "stages": {}}
    ctx = engine.EvalContext(company_code=scope.company_code, user_id=scope.user.id,
                             judge_model=data.get("judge_model"), use_cache=False)
    verdict = engine.run_one(ev, stage, trace, data.get("row"), ctx)
    return jsonify({"verdict": engine.result_dict(ev, stage, verdict)})


@bp.post("/evaluators/<int:evaluator_id>/calibrate")
@api
def calibrate(scope, evaluator_id):
    row = _get(scope, evaluator_id)
    data = body()
    ds = owned(EvalDataset, scope, int(data.get("dataset_id") or 0))
    save = not row.is_builtin or can_edit_builtin(scope)
    result = calibration.calibrate(scope, row, ds, version=data.get("dataset_version"),
                                   judge_model=data.get("judge_model"), save=save)
    if save:
        log(scope, "evaluator.calibrate", "evaluator", row.id, kappa=result.get("kappa"), rows=result.get("rows"))
    else:
        result["note"] = "Built-in evaluator: figures shown but not stored. Clone it to keep calibration results."
    return jsonify({"calibration": result})
