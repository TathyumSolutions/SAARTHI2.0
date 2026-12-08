"""Simulator: one question through the real pipeline (isolated: no Query
Logs, no learning, guardrail events not stored), traced stage by stage and
scored; compare two configurations; replay from a stage; save the trace or
turn it into a test case."""
import io
import json

from flask import jsonify, request, send_file

from app import db
from app.models.evaluation import EvalDataset, EvalSuite, EvalTrace
from app.services.evaluation import datasets, engine, exports, registry, simulator, suites

from . import bp
from ._common import ApiError, api, body, iso, log, owned

MAX_SIM_BUDGET = 2.0


def _items(scope, data):
    """Evaluators to score with: a suite, or a hand-picked list."""
    if data.get("suite_id"):
        s = owned(EvalSuite, scope, int(data["suite_id"]))
        cfg = suites.config_of(s)
        items, _ = suites.resolve_items(cfg)
        return items, cfg.get("rules"), cfg.get("gates")
    items = []
    for raw in data.get("evaluators") or []:
        row = registry.get_visible(scope.key, int(raw.get("evaluator_id") or 0))
        if row is None:
            continue
        ev = registry.as_config(row)
        stage = raw.get("stage") or ev["stages"][0]
        if stage in ev["stages"]:
            items.append({"evaluator": ev, "stage": stage})
    return items, None, None


def _row(scope, data):
    """(row, dataset params) when a dataset row is picked."""
    if not data.get("dataset_id"):
        return None, dict(data.get("params") or {})
    ds = owned(EvalDataset, scope, int(data["dataset_id"]))
    v = datasets.get_version(ds.id, data.get("dataset_version"))
    rows = {str(r.get("id")): r for r in ((v.rows if v else []) or [])}
    row = rows.get(str(data.get("row_id")))
    if data.get("row_id") and row is None:
        raise ApiError("That row is not in the dataset.", 404)
    return row, {**(ds.params or {}), **((v.params if v else {}) or {}), **(data.get("params") or {})}


def _ctx(scope, data):
    return engine.EvalContext(company_code=scope.company_code, user_id=scope.user.id,
                              judge_model=(data.get("judge_model") or "").strip() or None,
                              use_cache=bool(data.get("use_cache", True)))


def _budget(data):
    b = data.get("budget_usd")
    return min(float(b), MAX_SIM_BUDGET) if b not in (None, "") else MAX_SIM_BUDGET


@bp.post("/simulator/run")
@api
def sim_run(scope):
    data = body()
    items, rules, gates = _items(scope, data)
    row, params = _row(scope, data)
    result = simulator.run_question(scope, question=data.get("question"), row=row, dataset_params=params,
                                    config=simulator.clean_config(data.get("config") or {}), items=items,
                                    ectx=_ctx(scope, data), suite_rules=rules,
                                    gates=gates if data.get("use_gates") else None,
                                    stop_after=data.get("stop_after") or None, budget_usd=_budget(data))
    log(scope, "simulator.run", "simulator", None, route=result["trace"].get("route"),
        status=result["score"].get("status"))
    return jsonify({"result": result, "row": row})


@bp.post("/simulator/rescore")
@api
def sim_rescore(scope):
    """Scores a recorded trace again (e.g. with another suite) without re-running it."""
    data = body()
    if not isinstance(data.get("trace"), dict):
        raise ApiError("No trace to score.")
    items, rules, _ = _items(scope, data)
    row, _ = _row(scope, data)
    row = row or data.get("row")
    return jsonify({"result": {"trace": data["trace"],
                               **simulator.rescore(data["trace"], row, items, _ctx(scope, data), rules)}})


@bp.post("/simulator/compare")
@api
def sim_compare(scope):
    data = body()
    items, rules, _ = _items(scope, data)
    row, params = _row(scope, data)
    out = simulator.compare(scope, question=data.get("question"), row=row, dataset_params=params,
                            config_a=simulator.clean_config(data.get("config_a") or {}),
                            config_b=simulator.clean_config(data.get("config_b") or {}), items=items,
                            ectx=_ctx(scope, data), suite_rules=rules, pairwise=bool(data.get("pairwise")),
                            budget_usd=_budget(data) / 2)
    log(scope, "simulator.compare", "simulator", None)
    return jsonify(out)


@bp.post("/simulator/replay")
@api
def sim_replay(scope):
    data = body()
    if not isinstance(data.get("trace"), dict):
        raise ApiError("No trace to replay.")
    items, rules, _ = _items(scope, data)
    row, params = _row(scope, data)
    out = simulator.replay(scope, data["trace"], data.get("stage") or "", data.get("changes") or {}, row=row,
                           items=items, ectx=_ctx(scope, data), suite_rules=rules, dataset_params=params,
                           connection_id=data.get("connection_id"))
    log(scope, "simulator.replay", "simulator", None, stage=data.get("stage"))
    return jsonify({"result": out})


@bp.get("/simulator/replayable")
@api
def sim_replayable(scope):
    return jsonify({"partial": simulator.REPLAYABLE})


@bp.get("/simulator/traces")
@api
def list_traces(scope):
    rows = EvalTrace.query.filter_by(scope_key=scope.key).order_by(EvalTrace.id.desc()).limit(100).all()
    return jsonify({"traces": [{"id": t.id, "name": t.name, "question": t.question, "created_at": iso(t.created_at)}
                               for t in rows]})


@bp.get("/simulator/traces/<int:trace_id>")
@api
def get_trace(scope, trace_id):
    t = owned(EvalTrace, scope, trace_id)
    return jsonify({"trace": t.trace, "name": t.name})


@bp.post("/simulator/traces")
@api
def save_trace(scope):
    data = body()
    trace = data.get("trace")
    if not isinstance(trace, dict):
        raise ApiError("No trace to save.")
    t = EvalTrace(scope_key=scope.key, name=str(data.get("name") or trace.get("question") or "Trace")[:200],
                  question=trace.get("question"), trace=trace, created_by=scope.user.id)
    db.session.add(t)
    db.session.commit()
    log(scope, "simulator.save_trace", "trace", t.id)
    return jsonify({"id": t.id}), 201


@bp.delete("/simulator/traces/<int:trace_id>")
@api
def delete_trace(scope, trace_id):
    t = owned(EvalTrace, scope, trace_id)
    db.session.delete(t)
    db.session.commit()
    return jsonify({"status": "ok"})


@bp.post("/simulator/test-case")
@api
def test_case(scope):
    """A test case pre-filled from the trace. With dataset_id and row, the
    (corrected) row is appended to that dataset as a new version."""
    data = body()
    if data.get("row") and data.get("dataset_id"):
        ds = owned(EvalDataset, scope, int(data["dataset_id"]))
        if ds.kind != "test":
            raise ApiError("Choose a test dataset.")
        current = datasets.get_version(ds.id)
        existing = (current.rows if current else []) or []
        new = datasets.normalise_rows([data["row"]], "test", existing_ids={str(r.get("id")) for r in existing})
        problems = datasets.check_row(new[0], "test")
        if problems:
            raise ApiError("; ".join(problems))
        datasets.save_version(ds, existing + new, source="simulator", note="added from the simulator",
                              user_id=scope.user.id, params=current.params if current else None)
        log(scope, "dataset.add_row", "dataset", ds.id, row=new[0]["id"])
        return jsonify({"row": new[0], "dataset_version": ds.current_version})
    if not isinstance(data.get("trace"), dict):
        raise ApiError("No trace.")
    return jsonify({"row": datasets.from_trace(data["trace"])})


@bp.post("/simulator/export")
@api
def sim_export(scope):
    data = body()
    result = data.get("result") or {}
    if request.args.get("format") == "pdf":
        return send_file(io.BytesIO(exports.trace_pdf(result)), mimetype="application/pdf", as_attachment=True,
                         download_name="simulator_trace.pdf")
    return send_file(io.BytesIO(json.dumps(result, indent=2, default=str).encode()), mimetype="application/json",
                     as_attachment=True, download_name="simulator_trace.json")
