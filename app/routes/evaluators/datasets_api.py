"""Datasets: templates, upload (with column mapping, validation and a PII
scan), grid edits, imports, versions, reference snapshots and drift."""
import base64
import io

from flask import jsonify, request, send_file

from app import db
from app.models.evaluation import EvalDataset, EvalDatasetVersion
from app.services.evaluation import datasets

from . import bp
from ._common import ApiError, api, body, iso, log, owned


def _public(ds, version=None):
    return {"id": ds.id, "name": ds.name, "kind": ds.kind, "description": ds.description, "params": ds.params or {},
            "current_version": ds.current_version, "archived": ds.archived, "created_at": iso(ds.created_at),
            "updated_at": iso(ds.updated_at), "row_count": version.row_count if version else None}


@bp.get("/datasets")
@api
def list_datasets(scope):
    kind = request.args.get("kind")
    q = EvalDataset.query.filter_by(scope_key=scope.key, archived=False)
    if kind:
        q = q.filter_by(kind=kind)
    out = []
    for ds in q.order_by(EvalDataset.updated_at.desc()).all():
        out.append(_public(ds, datasets.get_version(ds.id)))
    return jsonify({"datasets": out})


@bp.get("/datasets/template")
@api
def dataset_template(scope):
    data, mime, filename = datasets.template(request.args.get("kind", "test"), request.args.get("format", "csv"))
    return send_file(io.BytesIO(data), mimetype=mime, as_attachment=True, download_name=filename)


@bp.post("/datasets/parse")
@api
def parse_upload(scope):
    """Step 1 of an upload: read the file, suggest a column mapping."""
    f = request.files.get("file")
    kind = request.form.get("kind", "test")
    if f is None:
        raise ApiError("Choose a file.")
    raw = f.read()
    if len(raw) > 10 * 1024 * 1024:
        raise ApiError("The file is larger than 10 MB.")
    headers, rows, first_line = datasets.read_table(raw, f.filename or "upload.csv")
    return jsonify({"headers": headers, "mapping": datasets.suggest_mapping(headers, kind),
                    "preview": rows[:5], "total": len(rows), "first_line": first_line,
                    "file": base64.b64encode(raw).decode("ascii"), "filename": f.filename})


@bp.post("/datasets/validate")
@api
def validate_upload(scope):
    """Step 2: apply the mapping, check every row, scan for personal data."""
    data = body()
    raw = base64.b64decode(data.get("file") or "")
    kind = data.get("kind", "test")
    _, rows, first_line = datasets.read_table(raw, data.get("filename") or "upload.csv")
    clean, errors = datasets.validate_rows(rows, data.get("mapping") or {}, kind, first_line)
    clean = datasets.normalise_rows(clean, kind)
    return jsonify({"rows": clean, "errors": errors, "pii": datasets.pii_scan(clean)})


@bp.post("/datasets")
@api
def create_dataset(scope):
    data = body()
    name = str(data.get("name") or "").strip()[:160]
    kind = data.get("kind") if data.get("kind") in ("test", "calibration") else "test"
    if not name:
        raise ApiError("Give the dataset a name.")
    ds = EvalDataset(scope_key=scope.key, name=name, kind=kind, description=str(data.get("description") or "")[:2000],
                     params=data.get("params") or {}, current_version=0, created_by=scope.user.id)
    db.session.add(ds)
    db.session.flush()
    rows = data.get("rows") or []
    if rows:
        _save_rows(ds, rows, {**data, "_user_id": scope.user.id}, source=data.get("source") or "upload")
    else:
        db.session.commit()
    log(scope, "dataset.create", "dataset", ds.id, name=name, rows=len(rows))
    return jsonify({"dataset": _public(ds, datasets.get_version(ds.id))}), 201


def _save_rows(ds, rows, data, source):
    kind = ds.kind
    rows = datasets.normalise_rows(rows, kind)
    problems = []
    for r in rows:
        for p in datasets.check_row(r, kind):
            problems.append(f"{r.get('id')}: {p}")
    if problems:
        raise ApiError("Fix these rows first: " + "; ".join(problems[:10]))
    if data.get("mask_pii"):
        rows = datasets.mask_pii(rows)
    return datasets.save_version(ds, rows, source=source, note=str(data.get("note") or ""),
                                 user_id=data.get("_user_id"), params=data.get("params"))


@bp.get("/datasets/<int:dataset_id>")
@api
def get_dataset(scope, dataset_id):
    ds = owned(EvalDataset, scope, dataset_id)
    v = datasets.get_version(ds.id, request.args.get("version", type=int))
    versions = [{"version": x.version, "row_count": x.row_count, "source": x.source, "note": x.note,
                 "created_at": iso(x.created_at)}
                for x in EvalDatasetVersion.query.filter_by(dataset_id=ds.id)
                .order_by(EvalDatasetVersion.version.desc()).all()]
    return jsonify({"dataset": _public(ds, v), "version": v.version if v else None,
                    "rows": (v.rows if v else []) or [], "version_params": (v.params if v else {}) or {},
                    "versions": versions})


@bp.put("/datasets/<int:dataset_id>")
@api
def save_dataset(scope, dataset_id):
    """Saves grid edits (or a replaced row set) as a new version."""
    ds = owned(EvalDataset, scope, dataset_id)
    data = body()
    if "name" in data and str(data["name"]).strip():
        ds.name = str(data["name"]).strip()[:160]
    if "description" in data:
        ds.description = str(data["description"] or "")[:2000]
    if "params" in data:
        ds.params = data["params"] or {}
    if "rows" in data:
        rows = data["rows"] or []
        if data.get("append"):
            current = datasets.get_version(ds.id)
            existing = (current.rows if current else []) or []
            ids = {str(r.get("id")) for r in existing}
            rows = existing + datasets.normalise_rows(rows, ds.kind, existing_ids=ids)
        _save_rows(ds, rows, {**data, "_user_id": scope.user.id}, source=data.get("source") or "grid")
    else:
        db.session.commit()
    log(scope, "dataset.save", "dataset", ds.id, version=ds.current_version)
    return jsonify({"dataset": _public(ds, datasets.get_version(ds.id))})


@bp.delete("/datasets/<int:dataset_id>")
@api
def archive_dataset(scope, dataset_id):
    ds = owned(EvalDataset, scope, dataset_id)
    ds.archived = True
    db.session.commit()
    log(scope, "dataset.archive", "dataset", ds.id)
    return jsonify({"status": "ok"})


@bp.get("/datasets/<int:dataset_id>/export")
@api
def export_dataset(scope, dataset_id):
    ds = owned(EvalDataset, scope, dataset_id)
    v = datasets.get_version(ds.id, request.args.get("version", type=int))
    data = datasets.to_csv((v.rows if v else []) or [], ds.kind)
    return send_file(io.BytesIO(data), mimetype="text/csv", as_attachment=True,
                     download_name=f"{ds.name.replace(' ', '_')}_v{v.version if v else 0}.csv")


@bp.get("/datasets/import/question-bank")
@api
def import_question_bank(scope):
    domain = request.args.get("domain", "")
    if not domain:
        from regression.bank import BANK_DIR
        return jsonify({"domains": sorted(p.stem for p in BANK_DIR.glob("*.yaml"))})
    if not domain.replace("_", "").replace("-", "").isalnum():
        raise ApiError("Unknown domain.")
    try:
        rows, params = datasets.from_question_bank(domain)
    except FileNotFoundError:
        raise ApiError("Unknown domain.", 404)
    return jsonify({"rows": rows, "params": params})


@bp.get("/datasets/import/query-logs")
@api
def import_query_logs(scope):
    rows = datasets.from_query_logs(scope, since=request.args.get("since"), until=request.args.get("until"),
                                    route=request.args.get("route"), feedback=request.args.get("feedback"),
                                    guardrail_findings=request.args.get("guardrail_findings") == "1",
                                    limit=min(500, request.args.get("limit", 200, type=int)))
    return jsonify({"rows": rows, "pii": datasets.pii_scan(rows)})


@bp.post("/datasets/<int:dataset_id>/snapshot")
@api
def snapshot_dataset(scope, dataset_id):
    """Runs each row's reference SQL read-only and stores the result as the
    expected value (a new version)."""
    from app.services.evaluation.access import pipeline_user
    ds = owned(EvalDataset, scope, dataset_id)
    data = body()
    v = datasets.get_version(ds.id)
    if v is None:
        raise ApiError("The dataset has no rows.")
    rows, report = datasets.snapshot(v.rows or [], user_id=pipeline_user(scope).id,
                                     connection_id=data.get("connection_id"),
                                     params={**(ds.params or {}), **(v.params or {})}, only_ids=data.get("ids") or ())
    if report.get("taken"):
        datasets.save_version(ds, rows, source="snapshot", note=f"{report['taken']} snapshots", user_id=scope.user.id,
                              params=v.params)
    log(scope, "dataset.snapshot", "dataset", ds.id, taken=report.get("taken"))
    return jsonify({"report": report, "dataset": _public(ds, datasets.get_version(ds.id))})


@bp.post("/datasets/<int:dataset_id>/drift")
@api
def drift_dataset(scope, dataset_id):
    from app.services.evaluation.access import pipeline_user
    ds = owned(EvalDataset, scope, dataset_id)
    v = datasets.get_version(ds.id)
    drift = datasets.drift_check((v.rows if v else []) or [], user_id=pipeline_user(scope).id,
                                 connection_id=body().get("connection_id"),
                                 params={**(ds.params or {}), **((v.params if v else {}) or {})})
    return jsonify({"drift": drift})
