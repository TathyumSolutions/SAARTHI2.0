"""Shared plumbing for the Evaluator API: auth, tenant scope, errors."""
from __future__ import annotations

from functools import wraps

from flask import jsonify, request
from flask_jwt_extended import jwt_required

from app.services.evaluation.access import AccessError, Scope, audit, resolve
from app.utils.decorators import governance_required


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def error(message: str, status: int = 400):
    return jsonify({"status": "error", "message": message}), status


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def company_arg() -> str:
    return (request.args.get("company") or body().get("company") or "").strip()


def api(fn):
    """@jwt_required + @governance_required, then the tenant scope (a
    superadmin may pass ?company=). The view gets the Scope first. Validation
    errors (ValueError subclasses) become 400s."""
    @wraps(fn)
    @jwt_required()
    @governance_required
    def wrapper(user, *args, **kwargs):
        try:
            scope = resolve(user, company_arg())
            return fn(scope, *args, **kwargs)
        except AccessError as e:
            return error(str(e), e.status)
        except ApiError as e:
            return error(str(e), e.status)
        except ValueError as e:
            from app import db
            db.session.rollback()
            return error(str(e), 400)
    return wrapper


def owned(model, scope: Scope, obj_id: int):
    """A row of the scope, or a 404."""
    row = model.query.filter_by(id=obj_id, scope_key=scope.key).first()
    if row is None:
        raise ApiError(f"{model.__name__.replace('Eval', '')} not found.", 404)
    return row


def log(scope: Scope, action: str, resource_type: str, resource_id=None, **details):
    audit(scope, action, resource_type, resource_id, details)


def iso(dt):
    return dt.isoformat() if dt else None
