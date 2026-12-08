"""Evaluators: list, validate, create, edit (every edit a new version),
clone and read a pinned version."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from . import judge
from .library import config_of, ensure_library
from .rules import RULE_TYPES
from .stages import ROUTES, STAGE_BY_KEY

SEVERITIES = ("critical", "major", "minor")
FIELDS = ("name", "description", "tags", "family", "type", "stages", "routes", "inputs", "params",
          "pass_threshold", "partial_threshold", "severity", "weight")


class EvaluatorError(ValueError):
    pass


def visible_query(scope_key: str):
    from app.models.evaluation import EvalEvaluator
    ensure_library()
    return EvalEvaluator.query.filter(EvalEvaluator.archived.is_(False)).filter(
        (EvalEvaluator.is_builtin.is_(True)) | (EvalEvaluator.scope_key == scope_key))


def get_visible(scope_key: str, evaluator_id: int):
    from app.models.evaluation import EvalEvaluator
    ensure_library()
    row = EvalEvaluator.query.get(int(evaluator_id))
    if row is None or not (row.is_builtin or row.scope_key == scope_key):
        return None
    return row


def as_config(row) -> Dict[str, Any]:
    return {"id": row.id, "version": row.version, "builtin_key": row.builtin_key, "is_builtin": row.is_builtin,
            **config_of(row)}


def public(row) -> Dict[str, Any]:
    return {**as_config(row), "calibration": row.calibration, "scope_key": row.scope_key,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
            "stage_names": [STAGE_BY_KEY.get(s, {}).get("name", s) for s in row.stages or []]}


def config_at(evaluator_id: int, version: Optional[int]) -> Optional[Dict[str, Any]]:
    from app.models.evaluation import EvalEvaluator, EvalEvaluatorVersion
    row = EvalEvaluator.query.get(int(evaluator_id))
    if row is None:
        return None
    if not version or int(version) == row.version:
        return as_config(row)
    v = EvalEvaluatorVersion.query.filter_by(evaluator_id=row.id, version=int(version)).first()
    if v is None:
        return as_config(row)
    return {"id": row.id, "version": v.version, "builtin_key": row.builtin_key, "is_builtin": row.is_builtin, **v.config}


def validate(cfg: Dict[str, Any]) -> Dict[str, Any]:
    """Cleans and checks an evaluator config; raises EvaluatorError."""
    from .rules.expression import ExpressionError, check_syntax

    out = {k: cfg.get(k) for k in FIELDS}
    out["name"] = str(out["name"] or "").strip()[:160]
    if not out["name"]:
        raise EvaluatorError("Give the evaluator a name.")
    if out["family"] not in ("rule", "llm"):
        raise EvaluatorError("Family must be rule or llm.")
    types = RULE_TYPES if out["family"] == "rule" else judge.TEMPLATES
    if out["type"] not in types:
        raise EvaluatorError(f"Unknown {'rule type' if out['family'] == 'rule' else 'LLM template'}: {out['type']}.")
    out["stages"] = [s for s in (out["stages"] or []) if s in STAGE_BY_KEY]
    if not out["stages"]:
        raise EvaluatorError("Attach the evaluator to at least one stage.")
    out["routes"] = [r for r in (out["routes"] or []) if r in ROUTES]
    out["tags"] = [str(t).strip()[:40] for t in (out["tags"] or []) if str(t).strip()][:20]
    out["inputs"] = {str(k): str(v).strip() for k, v in (out["inputs"] or {}).items() if str(v or "").strip()}
    specs = types[out["type"]]["inputs"]
    names = {s["name"] for s in specs}
    unknown = set(out["inputs"]) - names
    if unknown:
        raise EvaluatorError(f"Unknown input(s): {', '.join(sorted(unknown))}.")
    missing = [s["name"] for s in specs if s.get("required") and s["name"] not in out["inputs"]]
    if missing:
        raise EvaluatorError(f"Map the required input(s): {', '.join(missing)}.")
    params = dict(out["params"] or {})
    if out["family"] == "rule":
        if out["type"] == "expression":
            try:
                check_syntax(str(params.get("expression") or ""))
            except ExpressionError as e:
                raise EvaluatorError(f"Expression: {e}")
        if out["type"] == "text.regex" and params.get("pattern"):
            try:
                re.compile(params["pattern"])
            except re.error as e:
                raise EvaluatorError(f"Pattern: {e}")
        if out["type"] == "json.schema_valid" and isinstance(params.get("schema"), str):
            try:
                params["schema"] = json.loads(params["schema"])
            except ValueError as e:
                raise EvaluatorError(f"Schema is not valid JSON: {e}")
        for key in ("must", "must_not"):
            for p in params.get(key) or []:
                try:
                    re.compile(p)
                except re.error as e:
                    raise EvaluatorError(f"Clause '{p}': {e}")
    else:
        if params.get("scale") and params["scale"] not in judge.SCALES:
            raise EvaluatorError("Unknown score scale.")
        if out["type"] == "llm.custom" and not str(params.get("criterion") or "").strip():
            raise EvaluatorError("A custom rubric needs a criterion.")
        if params.get("votes") not in (None, "", 1, 3, "1", "3"):
            raise EvaluatorError("Votes must be 1 or 3.")
    out["params"] = params
    try:
        out["pass_threshold"] = float(out["pass_threshold"] if out["pass_threshold"] not in (None, "") else 1.0)
        out["partial_threshold"] = (None if out["partial_threshold"] in (None, "")
                                    else float(out["partial_threshold"]))
        out["weight"] = float(out["weight"] if out["weight"] not in (None, "") else 1.0)
    except (TypeError, ValueError):
        raise EvaluatorError("Thresholds and weight must be numbers.")
    if not 0 <= out["pass_threshold"] <= 1:
        raise EvaluatorError("The pass threshold is a score from 0 to 1.")
    if out["partial_threshold"] is not None and not 0 <= out["partial_threshold"] <= out["pass_threshold"]:
        raise EvaluatorError("The partial threshold must be between 0 and the pass threshold.")
    if not 0 < out["weight"] <= 100:
        raise EvaluatorError("Weight must be above 0.")
    out["severity"] = out["severity"] if out["severity"] in SEVERITIES else "major"
    out["description"] = str(out["description"] or "")[:2000]
    return out


def create(scope_key: str, cfg: Dict[str, Any], user_id: int, note: str = "created"):
    from app import db
    from app.models.evaluation import EvalEvaluator, EvalEvaluatorVersion
    clean = validate(cfg)
    row = EvalEvaluator(scope_key=scope_key, is_builtin=False, builtin_key=cfg.get("builtin_key"), version=1,
                        created_by=user_id, **clean)
    db.session.add(row)
    db.session.flush()
    db.session.add(EvalEvaluatorVersion(evaluator_id=row.id, version=1, config=clean, note=note, created_by=user_id))
    db.session.commit()
    return row


def update(row, cfg: Dict[str, Any], user_id: int, note: str = ""):
    from app import db
    from app.models.evaluation import EvalEvaluatorVersion
    clean = validate({**config_of(row), **cfg})
    if clean == config_of(row):
        return row
    for k, v in clean.items():
        setattr(row, k, v)
    row.version += 1
    row.calibration = None  # agreement figures belong to the old version
    db.session.add(EvalEvaluatorVersion(evaluator_id=row.id, version=row.version, config=clean,
                                        note=(note or "edited")[:300], created_by=user_id))
    db.session.commit()
    return row


def clone(row, scope_key: str, user_id: int, name: Optional[str] = None):
    cfg = {**config_of(row), "name": name or f"{row.name} (copy)", "builtin_key": row.builtin_key}
    return create(scope_key, cfg, user_id, note=f"cloned from #{row.id} v{row.version}")


def versions(row) -> List[Dict[str, Any]]:
    from app.models.evaluation import EvalEvaluatorVersion
    return [{"version": v.version, "note": v.note, "created_by": v.created_by,
             "created_at": v.created_at.isoformat() if v.created_at else None, "config": v.config}
            for v in EvalEvaluatorVersion.query.filter_by(evaluator_id=row.id)
            .order_by(EvalEvaluatorVersion.version.desc()).all()]
