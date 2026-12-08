"""
Settings > Saarthi Gateway - the signed-in user turns the Gateway on/off
and manages their own API keys. Login token only: an API key can never
create, list or revoke keys.
"""
import os
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request
from flask_jwt_extended import jwt_required

from app import db
from app.models.gateway_api_key import ALL_SCOPES
from app.services.audit_service import log_event
from app.services.gateway import keys as gateway_keys
from app.utils.auth_helpers import get_current_user

bp = Blueprint('gateway', __name__, url_prefix='/api/gateway')


def _public_base_url() -> str:
    """Where outside systems reach this app. GATEWAY_PUBLIC_URL wins (set
    it behind a reverse proxy); otherwise the URL this page was opened on."""
    configured = os.getenv('GATEWAY_PUBLIC_URL', '').strip().rstrip('/')
    return configured or request.host_url.rstrip('/')


def _mcp_url() -> str:
    """The MCP server's URL. It runs as its own process (see
    app/services/gateway/asgi.py), by default on port GATEWAY_MCP_PORT of
    the same host; set GATEWAY_MCP_URL when it is published elsewhere."""
    configured = os.getenv('GATEWAY_MCP_URL', '').strip()
    if configured:
        return configured
    base = urlsplit(_public_base_url())
    port = os.getenv('GATEWAY_MCP_PORT', '5002')
    return f"{base.scheme}://{base.hostname}:{port}/mcp"


def _user_or_401():
    user = get_current_user()
    if user is None:
        return None, (jsonify({'error': 'Authentication required'}), 401)
    return user, None


@bp.route('', methods=['GET'])
@jwt_required()
def get_gateway():
    """Gateway state for the Settings page: on/off, keys, endpoints."""
    user, error = _user_or_401()
    if error:
        return error
    return jsonify({
        'enabled': bool(user.gateway_enabled),
        'keys': [k.to_dict() for k in gateway_keys.list_keys(user)],
        'scopes': list(ALL_SCOPES),
        'rest_base_url': f"{_public_base_url()}/api/v1",
        'openapi_url': f"{_public_base_url()}/apispec_1.json",
        'mcp_url': _mcp_url(),
    })


@bp.route('/settings', methods=['PUT'])
@jwt_required()
def update_gateway_settings():
    user, error = _user_or_401()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    if not isinstance(data.get('enabled'), bool):
        return jsonify({'error': '"enabled" must be true or false'}), 400
    user.gateway_enabled = data['enabled']
    db.session.commit()
    log_event('gateway_enabled' if user.gateway_enabled else 'gateway_disabled',
              company_code=user.company_code, user_id=user.id, ip_address=request.remote_addr)
    return jsonify({'enabled': user.gateway_enabled})


@bp.route('/keys', methods=['POST'])
@jwt_required()
def create_gateway_key():
    user, error = _user_or_401()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    try:
        row, raw_key = gateway_keys.create_key(
            user, data.get('name'), scopes=data.get('scopes'), expires_in_days=data.get('expires_in_days'),
        )
    except gateway_keys.GatewayKeyError as e:
        return jsonify({'error': str(e)}), 400
    log_event('gateway_key_created', company_code=user.company_code, user_id=user.id,
              resource_type='gateway_api_key', resource_id=row.id,
              details={'name': row.name, 'scopes': row.scopes}, ip_address=request.remote_addr)
    # The only time the key is ever returned.
    return jsonify({'key': row.to_dict(), 'secret': raw_key}), 201


@bp.route('/keys/<int:key_id>', methods=['DELETE'])
@jwt_required()
def revoke_gateway_key(key_id):
    user, error = _user_or_401()
    if error:
        return error
    row = gateway_keys.revoke_key(user, key_id)
    if row is None:
        return jsonify({'error': 'Key not found'}), 404
    log_event('gateway_key_revoked', company_code=user.company_code, user_id=user.id,
              resource_type='gateway_api_key', resource_id=row.id, details={'name': row.name},
              ip_address=request.remote_addr)
    return jsonify({'key': row.to_dict()})
