"""Suites: evaluators per stage with weights and severity, gates and pass
rules; every save is a version."""
from flask import jsonify, request

from app import db
from app.models.evaluation import EvalDataset, EvalSuite, EvalSuiteVersion
from app.services.evaluation import datasets, suites
from app.services.evaluation.stages import STAGE_BY_KEY

from . import bp
from ._common import api, body, iso, log, owned


def _public(s):
    return {"id": s.id, "name": s.name, "description": s.description, "items": s.items or [],
            "gates": s.gates or [], "rules": suites.config_of(s)["rules"], "version": s.version,
            "archived": s.archived, "updated_at": iso(s.updated_at)}


@bp.get("/suites")
@api
def list_suites(scope):
    rows = EvalSuite.query.filter_by(scope_key=scope.key, archived=False).order_by(EvalSuite.name).all()
    return jsonify({"suites": [_public(s) for s in rows]})


@bp.get("/suites/default")
@api
def default_suite(scope):
    """The "Saarthi core" starting point, not yet saved."""
    return jsonify({"suite": suites.default_suite_data()})


@bp.post("/suites")
@api
def create_suite(scope):
    s = suites.save(scope.key, body(), scope.user.id)
    log(scope, "suite.create", "suite", s.id, name=s.name)
    return jsonify({"suite": _public(s)}), 201


@bp.get("/suites/<int:suite_id>")
@api
def get_suite(scope, suite_id):
    s = owned(EvalSuite, scope, suite_id)
    versions = [{"version": v.version, "created_at": iso(v.created_at)} for v in
                EvalSuiteVersion.query.filter_by(suite_id=s.id).order_by(EvalSuiteVersion.version.desc()).all()]
    items, _ = suites.resolve_items(suites.config_of(s))
    return jsonify({"suite": _public(s), "versions": versions,
                    "resolved": [{"evaluator_id": i["evaluator"]["id"], "name": i["evaluator"]["name"],
                                  "family": i["evaluator"]["family"], "stage": i["stage"],
                                  "stage_name": STAGE_BY_KEY.get(i["stage"], {}).get("name", i["stage"]),
                                  "weight": i.get("weight") or i["evaluator"].get("weight"),
                                  "severity": i.get("severity") or i["evaluator"].get("severity")} for i in items]})


@bp.put("/suites/<int:suite_id>")
@api
def update_suite(scope, suite_id):
    s = owned(EvalSuite, scope, suite_id)
    before = s.version
    s = suites.save(scope.key, body(), scope.user.id, suite=s)
    if s.version != before:
        log(scope, "suite.update", "suite", s.id, version=s.version)
    return jsonify({"suite": _public(s)})


@bp.delete("/suites/<int:suite_id>")
@api
def archive_suite(scope, suite_id):
    s = owned(EvalSuite, scope, suite_id)
    s.archived = True
    db.session.commit()
    log(scope, "suite.archive", "suite", s.id)
    return jsonify({"status": "ok"})


@bp.get("/suites/<int:suite_id>/coverage")
@api
def suite_coverage(scope, suite_id):
    """Per evaluator: how many rows of a dataset carry the ground truth it needs."""
    s = owned(EvalSuite, scope, suite_id)
    ds = owned(EvalDataset, scope, request.args.get("dataset_id", type=int) or 0)
    v = datasets.get_version(ds.id)
    items, _ = suites.resolve_items(suites.config_of(s))
    rows = datasets.select_rows((v.rows if v else []) or [])
    return jsonify({"rows": len(rows), "coverage": suites.coverage(items, rows)})
