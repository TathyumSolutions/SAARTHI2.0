"""
Security Guardrails API (Governance > Security Guardrails).

Company admins and superadmins only. Every route works on the caller's tenant: their company, or
their own account when they have no company. Policy and provider changes
are written to the audit log; provider secrets are encrypted at rest and
never returned.
"""
import json
from datetime import datetime, timedelta

from flask import Blueprint, Response, jsonify, request
from flask_jwt_extended import jwt_required

from app import db, limiter
from app.models.guardrail_event import GuardrailEvent
from app.models.guardrail_provider import GuardrailProvider
from app.models.model_config import ModelConfiguration
from app.models.user import User
from app.services.audit_service import log_event
from app.services.guardrails import catalog as guard_catalog, usage as guard_usage
from app.services.guardrails.context import GuardContext
from app.services.guardrails.findings import strongest
from app.services.guardrails.input_guard import run_input_checks
from app.services.guardrails.masking import mask_text
from app.services.guardrails.output_guard import run_output_checks
from app.services.guardrails.policy import (
    CAPABILITY_ENGINES, DEFAULT_POLICY, ENGINE_LABELS, PII_TYPES, PROVIDER_TYPES, PolicyError,
    invalidate_cache, load_policy, policy_version, required_providers, save_policy, scope_for_user,
    validate_policy,
)
from app.services.guardrails.providers.registry import EngineRunner, clear_cache, decrypt_secrets
from app.services.guardrails.providers.schemas import PROVIDER_SCHEMAS, secret_keys, split_fields
from app.utils.crypto import encrypt
from app.utils.decorators import governance_required

bp = Blueprint('guardrails', __name__, url_prefix='/api/guardrails')

_TEST_TEXT_LIMIT = 20000


def _error(message, status=400):
    return jsonify({"status": "error", "message": message}), status


def _audit(user, action, details):
    log_event(action, company_code=user.company_code, user_id=user.id, resource_type='guardrails',
              resource_id=scope_for_user(user), details=details, ip_address=request.remote_addr)


def _warnings(scope_key, policy):
    enabled = {r.provider_type for r in GuardrailProvider.query.filter_by(scope_key=scope_key, enabled=True).all()}
    missing = [p for p in required_providers(policy) if p not in enabled]
    return [f"{ENGINE_LABELS[p]} is selected for a ticked check but is not connected - "
            f"the provider-failure setting applies until it is." for p in missing]


# ------------------------------------------------------------------
# Catalog + policy
# ------------------------------------------------------------------
@bp.route('/catalog', methods=['GET'])
@jwt_required()
@governance_required
def catalog(user):
    """Everything the page needs to render its forms."""
    rows = ModelConfiguration.query.filter(
        (ModelConfiguration.company_code == user.company_code) if user.company_code
        else (ModelConfiguration.user_id == user.id)
    ).all()
    models = sorted({r.model for r in rows if r.model})
    return jsonify({
        "pii_types": PII_TYPES,
        "engine_labels": ENGINE_LABELS,
        "capability_engines": CAPABILITY_ENGINES,
        "provider_schemas": PROVIDER_SCHEMAS,
        "defaults": DEFAULT_POLICY,
        "judge_models": models,
    })


@bp.route('/policy', methods=['GET'])
@jwt_required()
@governance_required
def get_policy(user):
    scope_key = scope_for_user(user)
    policy = load_policy(scope_key)
    return jsonify({"policy": policy, "version": policy_version(scope_key), "warnings": _warnings(scope_key, policy)})


def _save(user, raw, expected_version=None, action='guardrails.policy.update'):
    scope_key = scope_for_user(user)
    invalidate_cache(scope_key)
    current_version = policy_version(scope_key)
    if expected_version is not None and int(expected_version) != current_version:
        return _error("Another admin changed this policy since you opened it. Reload the page to see their "
                      "changes, then apply yours again.", 409)
    try:
        policy, version = save_policy(scope_key, raw, user.id)
    except PolicyError as e:
        return _error(str(e))
    clear_cache()
    general = policy["general"]
    _audit(user, action, {"version": version, "enabled": general["enabled"],
                          "mode": "monitor" if general["monitor_mode"] else "enforce"})
    return jsonify({"status": "success", "policy": policy, "version": version,
                    "warnings": _warnings(scope_key, policy)})


@bp.route('/policy', methods=['PUT'])
@jwt_required()
@governance_required
def update_policy(user):
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get("policy"), dict):
        return _error("'policy' must be an object")
    return _save(user, data["policy"], data.get("version"))


@bp.route('/policy/reset', methods=['POST'])
@jwt_required()
@governance_required
def reset_policy(user):
    return _save(user, {}, action='guardrails.policy.reset')


@bp.route('/policy/export', methods=['GET'])
@jwt_required()
@governance_required
def export_policy(user):
    policy = load_policy(scope_for_user(user))
    body = json.dumps({"saarthi_guardrails_policy": 1, "exported_at": datetime.utcnow().isoformat() + "Z",
                       "policy": policy}, indent=2)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=saarthi-guardrails-policy.json"})


@bp.route('/policy/import', methods=['POST'])
@jwt_required()
@governance_required
def import_policy(user):
    data = request.get_json(silent=True) or {}
    policy = data.get("policy") if isinstance(data.get("policy"), dict) else None
    if policy is None:
        return _error("The file is not a Saarthi guardrails policy export.")
    return _save(user, policy, action='guardrails.policy.import')


# ------------------------------------------------------------------
# Guardrail cards (Governance > Security Guardrails)
# ------------------------------------------------------------------
def _families(scope_key):
    rows = {r.provider_type: r for r in GuardrailProvider.query.filter_by(scope_key=scope_key).all()}
    out = []
    for key, fam in guard_catalog.FAMILIES.items():
        engines = []
        for engine in fam["engines"]:
            row = rows.get(engine)
            connected = engine.startswith("builtin") or bool(row and row.enabled)
            engines.append({"engine": engine, "label": ENGINE_LABELS.get(engine, engine), "connected": connected,
                            "configured": engine.startswith("builtin") or row is not None,
                            "last_test_status": row.last_test_status if row else None})
        out.append({"key": key, "label": fam["label"], "description": fam["description"],
                    "default": bool(fam.get("default")), "engines": engines,
                    "connected": any(e["connected"] for e in engines)})
    return out


@bp.route('/cards', methods=['GET'])
@jwt_required()
@governance_required
def list_cards(user):
    """The sixteen input and output guardrails, provider families and token usage."""
    scope_key = scope_for_user(user)
    policy = load_policy(scope_key)
    try:
        days = max(1, min(365, int(request.args.get('days', 30))))
    except ValueError:
        days = 30
    return jsonify({
        "version": policy_version(scope_key),
        "general": policy["general"],
        "families": _families(scope_key),
        "cards": [guard_catalog.public_card(c, policy) for c in guard_catalog.CARDS],
        "usage": guard_usage.summary(scope_key, days),
        "pii_types": PII_TYPES,
        "warnings": _warnings(scope_key, policy),
    })


@bp.route('/cards/<string:card_id>', methods=['PUT'])
@jwt_required()
@governance_required
def update_card(user, card_id):
    """Turn one guardrail on or off, move it to another provider, or change its settings.
    Body: {"enabled": bool, "engine": str, "action": str, "params": {...}, "version": int}"""
    data = request.get_json(silent=True) or {}
    if card_id not in guard_catalog.CARD_BY_ID:
        return _error("Unknown guardrail.", 404)
    scope_key = scope_for_user(user)
    invalidate_cache(scope_key)
    try:
        policy = guard_catalog.apply(load_policy(scope_key), card_id, enabled=bool(data.get("enabled")),
                                     engine=data.get("engine") or None, action=data.get("action") or None,
                                     params=data.get("params") if isinstance(data.get("params"), dict) else {})
    except PolicyError as e:
        return _error(str(e))
    response = _save(user, policy, data.get("version"), action=f'guardrails.card.{card_id}')
    if isinstance(response, tuple):  # _error(): (response, status)
        return response
    body = response.get_json()
    card = guard_catalog.CARD_BY_ID[card_id]
    body["card"] = guard_catalog.public_card(card, body["policy"])
    body.pop("policy", None)
    return jsonify(body)


@bp.route('/usage', methods=['GET'])
@jwt_required()
@governance_required
def usage_summary(user):
    try:
        days = max(1, min(365, int(request.args.get('days', 30))))
    except ValueError:
        days = 30
    return jsonify(guard_usage.summary(scope_for_user(user), days))


# ------------------------------------------------------------------
# Providers
# ------------------------------------------------------------------
def _provider_payload(provider_type, row):
    schema = PROVIDER_SCHEMAS[provider_type]
    secrets = decrypt_secrets(row.secrets_enc) if row else {}
    config = dict(row.config or {}) if row else {}
    for field in schema["fields"]:
        if not field.get("secret") and field["key"] not in config:
            config[field["key"]] = field.get("default", [] if field["type"] == "list" else "")
    return {
        "provider_type": provider_type,
        "label": schema["label"],
        "enabled": bool(row and row.enabled),
        "configured": row is not None,
        "config": config,
        "secrets_set": {k: bool(secrets.get(k)) for k in secret_keys(provider_type)},
        "last_test_status": row.last_test_status if row else None,
        "last_test_message": row.last_test_message if row else None,
        "last_tested_at": row.last_tested_at.isoformat() if row and row.last_tested_at else None,
    }


def _merged_values(provider_type, row, values):
    """Submitted values over stored ones; a blank secret keeps the saved one."""
    stored_secrets = decrypt_secrets(row.secrets_enc) if row else {}
    config, secrets = split_fields(provider_type, values or {})
    merged_secrets = {**stored_secrets, **secrets}
    for key in (values or {}).get("clear_secrets") or []:
        merged_secrets.pop(key, None)
    return config, {k: v for k, v in merged_secrets.items() if k in secret_keys(provider_type)}


def _missing_required(provider_type, config, secrets):
    missing = []
    for field in PROVIDER_SCHEMAS[provider_type]["fields"]:
        if not field.get("required"):
            continue
        show_if = field.get("show_if") or {}
        if any(config.get(k) != v for k, v in show_if.items()):
            continue
        source = secrets if field.get("secret") else config
        if not str(source.get(field["key"]) or "").strip():
            missing.append(field["label"])
    return missing


@bp.route('/providers', methods=['GET'])
@jwt_required()
@governance_required
def list_providers(user):
    scope_key = scope_for_user(user)
    rows = {r.provider_type: r for r in GuardrailProvider.query.filter_by(scope_key=scope_key).all()}
    return jsonify({"providers": [_provider_payload(t, rows.get(t)) for t in PROVIDER_TYPES]})


@bp.route('/providers/<string:provider_type>', methods=['PUT'])
@jwt_required()
@governance_required
def save_provider(user, provider_type):
    if provider_type not in PROVIDER_TYPES:
        return _error("Unknown provider", 404)
    data = request.get_json(silent=True) or {}
    scope_key = scope_for_user(user)
    row = GuardrailProvider.query.filter_by(scope_key=scope_key, provider_type=provider_type).first()
    config, secrets = _merged_values(provider_type, row, data.get("values") or {})
    enabled = bool(data.get("enabled"))
    if enabled:
        missing = _missing_required(provider_type, config, secrets)
        if missing:
            return _error(f"Fill in {', '.join(missing)} before enabling {PROVIDER_SCHEMAS[provider_type]['label']}.")
    if row is None:
        row = GuardrailProvider(scope_key=scope_key, provider_type=provider_type)
        db.session.add(row)
    row.enabled = enabled
    row.config = config
    row.secrets_enc = encrypt(json.dumps(secrets)) if secrets else None
    row.updated_by = user.id
    db.session.commit()
    clear_cache()
    _audit(user, 'guardrails.provider.update', {"provider": provider_type, "enabled": enabled,
                                                 "secrets_updated": sorted(k for k in (data.get("values") or {})
                                                                           if k in secret_keys(provider_type)
                                                                           and str((data.get("values") or {})[k]).strip())})
    return jsonify({"status": "success", "provider": _provider_payload(provider_type, row)})


@bp.route('/providers/<string:provider_type>/test', methods=['POST'])
@jwt_required()
@governance_required
@limiter.limit("10 per minute")
def test_provider(user, provider_type):
    if provider_type not in PROVIDER_TYPES:
        return _error("Unknown provider", 404)
    data = request.get_json(silent=True) or {}
    scope_key = scope_for_user(user)
    row = GuardrailProvider.query.filter_by(scope_key=scope_key, provider_type=provider_type).first()
    config, secrets = _merged_values(provider_type, row, data.get("values") or {})
    missing = _missing_required(provider_type, config, secrets)
    if missing:
        return _error(f"Fill in {', '.join(missing)} first.")
    runner = EngineRunner(scope_key, load_policy(scope_key))
    try:
        message, ok = runner.test(provider_type, config, secrets), True
    except Exception as e:
        message, ok = str(e)[:500], False
    if row is not None:
        row.last_test_status = "ok" if ok else "error"
        row.last_test_message = message
        row.last_tested_at = datetime.utcnow()
        db.session.commit()
    return jsonify({"status": "success" if ok else "error", "ok": ok, "message": message})


@bp.route('/providers/<string:provider_type>', methods=['DELETE'])
@jwt_required()
@governance_required
def delete_provider(user, provider_type):
    if provider_type not in PROVIDER_TYPES:
        return _error("Unknown provider", 404)
    row = GuardrailProvider.query.filter_by(scope_key=scope_for_user(user), provider_type=provider_type).first()
    if row is not None:
        db.session.delete(row)
        db.session.commit()
        clear_cache()
        _audit(user, 'guardrails.provider.delete', {"provider": provider_type})
    return jsonify({"status": "success"})


# ------------------------------------------------------------------
# Test console
# ------------------------------------------------------------------
@bp.route('/test', methods=['POST'])
@jwt_required()
@governance_required
@limiter.limit("30 per minute")
def test_console(user):
    """Runs the checks on pasted text without running a query or logging
    anything. Uses the unsaved policy from the page when one is sent, and
    always shows what Enforce mode would do."""
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "")[:_TEST_TEXT_LIMIT]
    stage = data.get("stage") if data.get("stage") in ("input", "output") else "input"
    question = str(data.get("question") or "")[:_TEST_TEXT_LIMIT]
    context = str(data.get("context") or "")[:_TEST_TEXT_LIMIT]
    if not text.strip():
        return _error("Enter some text to test.")
    try:
        policy = validate_policy(data["policy"]) if isinstance(data.get("policy"), dict) else load_policy(scope_for_user(user))
    except PolicyError as e:
        return _error(str(e))
    policy["general"]["monitor_mode"] = False
    policy["general"]["enabled"] = True
    scope_key = scope_for_user(user)
    ctx = GuardContext(scope_key, policy, role="user")
    runner = EngineRunner(scope_key, policy, builtin_pii_masker=lambda t: mask_text(t, ctx.detect_pii(t)))
    if stage == "input":
        results = run_input_checks(text, ctx, runner)
        transformed = mask_text(text, ctx.detect_pii(text)) if any(r.check == "pii" and r.flagged for r in results) else text
        verification = {}
    else:
        response = {"answer": text, "router_decision": "FILES" if context.strip() else "GENERAL", "table": []}
        grounding = {"context": [context] if context.strip() else [], "table": [], "totals": {}}
        results, working, verification = run_output_checks(
            question, response, grounding, ctx, runner,
            {"model_name": data.get("model_name") or "", "custom_key": "", "company_code": user.company_code,
             "user_id": user.id})
        transformed = working["answer"]
    blocked = next((r for r in results if r.action == "block"), None)
    return jsonify({
        "status": "success",
        "outcome": strongest([r.action for r in results]),
        "message": blocked.message if blocked else "",
        "transformed": blocked.message if blocked else transformed,
        "results": [r.summary() for r in results],
        "verification": verification,
        "provider_errors": runner.errors,
    })


# ------------------------------------------------------------------
# Violations log
# ------------------------------------------------------------------
@bp.route('/events', methods=['GET'])
@jwt_required()
@governance_required
def list_events(user):
    scope_key = scope_for_user(user)
    try:
        days = max(1, min(3650, int(request.args.get('days', 30))))
        page = max(1, int(request.args.get('page', 1)))
        per_page = max(1, min(200, int(request.args.get('per_page', 50))))
    except ValueError:
        return _error("days, page and per_page must be numbers")
    since = datetime.utcnow() - timedelta(days=days)
    query = GuardrailEvent.query.filter(GuardrailEvent.scope_key == scope_key, GuardrailEvent.created_at >= since)
    for arg, column in (("check", GuardrailEvent.check_name), ("action", GuardrailEvent.action),
                        ("stage", GuardrailEvent.stage), ("channel", GuardrailEvent.channel)):
        if request.args.get(arg):
            query = query.filter(column == request.args[arg])
    if request.args.get('user_id'):
        try:
            query = query.filter(GuardrailEvent.user_id == int(request.args['user_id']))
        except ValueError:
            return _error("user_id must be a number")

    by_check, by_action = {}, {}
    for event in query.with_entities(GuardrailEvent.check_name, GuardrailEvent.action).all():
        by_check[event[0]] = by_check.get(event[0], 0) + 1
        by_action[event[1]] = by_action.get(event[1], 0) + 1

    total = query.count()
    rows = query.order_by(GuardrailEvent.created_at.desc()).offset((page - 1) * per_page).limit(per_page).all()
    user_ids = {r.user_id for r in rows if r.user_id}
    names = {u.id: (u.name or u.email) for u in User.query.filter(User.id.in_(user_ids)).all()} if user_ids else {}
    items = []
    for row in rows:
        item = row.to_dict()
        item["user_name"] = names.get(row.user_id)
        items.append(item)
    return jsonify({"events": items, "total": total, "page": page, "per_page": per_page,
                    "summary": {"by_check": by_check, "by_action": by_action}})
