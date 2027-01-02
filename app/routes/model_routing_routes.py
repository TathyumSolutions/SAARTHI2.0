"""Model Routing API - admins only, always scoped to the admin's own
organisation."""
from collections import OrderedDict
from datetime import datetime, timedelta

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from app import db
from app.models.llm_call_log import LLMCallLog
from app.models.model_routing import ApprovedModel, RoutingTestCase, RoutingTestResult
from app.models.user import ROLE_ADMIN, User
from app.services import model_routing_service as routing
from app.services.audit_service import log_event
from app.services.llm_providers import validate_dynamic_model_id
from app.services.model_routing_service import RoutingValidationError
from app.services.model_routing_tests import TestSetupError, check_reference_sql, parse_csv, run_test
from app.utils.auth_helpers import get_current_user
from app.utils.decorators import governance_required

bp = Blueprint('model_routing', __name__, url_prefix='/api/model-routing')


def _error(message, status=400):
    return jsonify({'status': 'error', 'message': str(message)}), status


@bp.errorhandler(TestSetupError)
@bp.errorhandler(RoutingValidationError)
def _invalid(exc):
    db.session.rollback()
    return _error(exc)


def _audit(user, action, details):
    log_event(action, company_code=user.company_code, user_id=user.id,
              resource_type='model_routing', details=details, ip_address=request.remote_addr)


def _state(org_key) -> dict:
    cfg = routing.to_config(routing.get_settings(org_key))
    approved = routing.approved_models(org_key)
    waiting = OrderedDict()
    for row in routing.org_configurations(org_key):
        key = routing.model_key(row.model)
        if key and key not in approved:
            waiting[key] = routing.runtime_name(row.model)
    return {
        'status': 'success', 'settings': cfg,
        'steps': [{'key': s['key'], 'label': s['label'], 'default_min': s['min']} for s in routing.STEPS],
        'approved_models': [
            {**m.to_dict(), 'price_known': routing._estimate_cost(m, routing.DEFAULT_TOKENS) is not None}
            for m in approved.values()],
        'waiting_models': list(waiting.values()),
        'selection': routing.describe(org_key, cfg),
        'min_test_cases': routing.MIN_TEST_CASES,
    }


@bp.route('/access', methods=['GET'])
@jwt_required()
def access():
    """Whether to show the Model Routing link. Not a security check."""
    user = get_current_user()
    return jsonify({'admin': bool(user and user.role == ROLE_ADMIN)}), 200


@bp.route('', methods=['GET'])
@jwt_required()
@governance_required
def get_routing(user):
    return jsonify(_state(routing.org_key_for(user.id))), 200


@bp.route('', methods=['PUT'])
@jwt_required()
@governance_required
def save_routing(user):
    org_key = routing.org_key_for(user.id)
    cfg = routing.clean_config(org_key, request.get_json(silent=True))
    row = routing.get_settings(org_key)
    before = routing.to_config(row)
    for field, value in cfg.items():
        setattr(row, field, value)
    row.updated_by = user.id
    db.session.commit()
    changed = {k: {'from': before[k], 'to': cfg[k]} for k in cfg if before[k] != cfg[k]}
    if changed:
        _audit(user, 'model_routing_updated', changed)
    return jsonify(_state(org_key)), 200


@bp.route('/preview', methods=['POST'])
@jwt_required()
@governance_required
def preview_routing(user):
    """What each step would run on with these settings. Saves nothing."""
    org_key = routing.org_key_for(user.id)
    cfg = routing.clean_config(org_key, request.get_json(silent=True))
    return jsonify({'status': 'success', 'selection': routing.describe(org_key, cfg)}), 200


# --------------------------------------------------------- approved models

@bp.route('/approved', methods=['POST'])
@jwt_required()
@governance_required
def add_approved(user):
    org_key = routing.org_key_for(user.id)
    model = str((request.get_json(silent=True) or {}).get('model') or '').strip()
    name = routing.runtime_name(model)
    problem = validate_dynamic_model_id(name[len('api://'):]) if name.startswith('api://') else None
    if problem:
        return _error(problem)
    row = routing.approve_model(org_key, model, user.id)
    _audit(user, 'model_approved', {'model': row.model})
    return jsonify(_state(org_key)), 200


@bp.route('/approved/<int:model_id>', methods=['PATCH'])
@jwt_required()
@governance_required
def edit_approved(user, model_id):
    org_key = routing.org_key_for(user.id)
    row = ApprovedModel.query.filter_by(id=model_id, org_key=org_key).first()
    if not row:
        return _error('Approved model not found.', 404)
    data, changes = request.get_json(silent=True) or {}, {}
    for field in ('input_per_1m', 'output_per_1m', 'cost_per_call'):
        if field in data:
            value = data[field]
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0):
                return _error('Prices must be numbers of 0 or more, or empty.')
            changes[field] = value
    if 'supports_tools' in data:
        if not isinstance(data['supports_tools'], bool):
            return _error('supports_tools must be true or false.')
        changes['supports_tools'] = data['supports_tools']
    for field, value in changes.items():
        setattr(row, field, value)
    routing.invalidate_metrics(org_key)
    db.session.commit()
    _audit(user, 'approved_model_updated', {'model': row.model, **changes})
    return jsonify(_state(org_key)), 200


@bp.route('/approved/<int:model_id>', methods=['DELETE'])
@jwt_required()
@governance_required
def remove_approved(user, model_id):
    org_key = routing.org_key_for(user.id)
    row = ApprovedModel.query.filter_by(id=model_id, org_key=org_key).first()
    if not row:
        return _error('Approved model not found.', 404)
    uses = routing.model_uses(routing.to_config(routing.get_settings(org_key)), row.model_key)
    if uses:
        return _error(f"{routing.display_name(row.model)} is still used as: {', '.join(uses)}. Change that first.", 409)
    name = row.model
    db.session.delete(row)
    routing.invalidate_metrics(org_key)
    db.session.commit()
    _audit(user, 'model_approval_removed', {'model': name})
    return jsonify(_state(org_key)), 200


# ---------------------------------------------------------- accuracy tests

def _tests(org_key) -> dict:
    cases = RoutingTestCase.query.filter_by(org_key=org_key).order_by(RoutingTestCase.id).all()
    summary = {}
    for r in RoutingTestResult.query.filter_by(org_key=org_key).all():
        entry = summary.setdefault((r.step, r.model_key), {'passed': 0, 'failed': 0, 'not_used': 0})
        entry[r.status] += 1
    return {
        'status': 'success', 'cases': [c.to_dict() for c in cases],
        'results': [{'step': s, 'model': m, **counts} for (s, m), counts in sorted(summary.items())],
        'min_test_cases': routing.MIN_TEST_CASES,
    }


@bp.route('/tests', methods=['GET'])
@jwt_required()
@governance_required
def list_tests(user):
    return jsonify(_tests(routing.org_key_for(user.id))), 200


@bp.route('/tests', methods=['POST'])
@jwt_required()
@governance_required
def add_test(user):
    org_key, data = routing.org_key_for(user.id), request.get_json(silent=True) or {}
    question, expected, sql = (str(data.get(f) or '').strip() for f in ('question', 'expected', 'reference_sql'))
    if not question or not (expected or sql):
        return _error('Enter the question, and either its correct answer or reference SQL.')
    db.session.add(RoutingTestCase(org_key=org_key, question=question, expected=expected,
                                   reference_sql=check_reference_sql(sql) if sql else None, created_by=user.id))
    db.session.commit()
    return jsonify(_tests(org_key)), 201


@bp.route('/tests/import', methods=['POST'])
@jwt_required()
@governance_required
def import_tests(user):
    """CSV with question, expected and/or reference_sql columns. Questions
    already in the list are skipped, so a file can be imported again."""
    org_key = routing.org_key_for(user.id)
    cases = parse_csv(str((request.get_json(silent=True) or {}).get('csv') or ''))
    known = {c.question.lower() for c in RoutingTestCase.query.filter_by(org_key=org_key).all()}
    added = 0
    for case in cases:
        if case['question'].lower() not in known:
            known.add(case['question'].lower())
            db.session.add(RoutingTestCase(org_key=org_key, created_by=user.id, **case))
            added += 1
    db.session.commit()
    return jsonify({**_tests(org_key), 'added': added, 'skipped': len(cases) - added}), 201


@bp.route('/tests/<int:case_id>', methods=['DELETE'])
@jwt_required()
@governance_required
def delete_test(user, case_id):
    org_key = routing.org_key_for(user.id)
    case = RoutingTestCase.query.filter_by(id=case_id, org_key=org_key).first()
    if not case:
        return _error('Test question not found.', 404)
    RoutingTestResult.query.filter_by(case_id=case.id, org_key=org_key).delete()
    db.session.delete(case)
    routing.invalidate_metrics(org_key)
    db.session.commit()
    return jsonify(_tests(org_key)), 200


@bp.route('/tests/<int:case_id>/run', methods=['POST'])
@jwt_required()
@governance_required
def run_one_test(user, case_id):
    org_key, data = routing.org_key_for(user.id), request.get_json(silent=True) or {}
    case = RoutingTestCase.query.filter_by(id=case_id, org_key=org_key).first()
    if not case:
        return _error('Test question not found.', 404)
    step, model = data.get('step'), str(data.get('model') or '')
    if step not in routing.STEP_BY_KEY:
        return _error('Choose a step to test.')
    approved = routing.approved_models(org_key).get(routing.model_key(model))
    if not approved:
        return _error('Only approved models can be tested.')
    return jsonify({'status': 'success', 'result': run_test(user, case, step, approved.model)}), 200


# ------------------------------------------------------------------- usage

@bp.route('/usage', methods=['GET'])
@jwt_required()
@governance_required
def usage(user):
    """Models, tokens, cost and backups per question. Never prompts or data."""
    org_key = routing.org_key_for(user.id)
    days = min(max(request.args.get('days', 7, type=int), 1), 90)
    ids = routing._org_user_ids(org_key)
    calls = (LLMCallLog.query
             .filter(LLMCallLog.user_id.in_(ids), LLMCallLog.request_id.isnot(None),
                     LLMCallLog.created_at >= datetime.utcnow() - timedelta(days=days))
             .order_by(LLMCallLog.id.desc()).limit(2000).all())
    names = {u.id: u.name for u in User.query.filter(User.id.in_(ids)).all()}
    questions = OrderedDict()
    for c in calls:
        q = questions.setdefault(c.request_id, {
            'request_id': c.request_id, 'at': c.created_at.isoformat() + 'Z', 'user': names.get(c.user_id, ''),
            'tokens': 0, 'cost': 0.0, 'backup_used': False, 'errors': 0, 'calls': []})
        q['tokens'] += c.total_tokens or 0
        q['cost'] += c.cost or 0
        q['backup_used'] |= bool(c.routing_backup_used)
        q['errors'] += c.status == 'error'
        q['calls'].insert(0, {
            'purpose': c.purpose, 'step': c.routing_step, 'model': c.model, 'tokens': c.total_tokens,
            'cost': c.cost, 'duration_ms': c.duration_ms, 'status': c.status,
            'method': c.routing_method, 'priority': c.routing_priority, 'reason': c.routing_reason,
            'backup': bool(c.routing_backup_used)})
    return jsonify({'status': 'success', 'days': days, 'questions': list(questions.values())[:50]}), 200
