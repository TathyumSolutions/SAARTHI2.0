"""
Data Sources > Integrations > MCP Servers - register external MCP servers
as data sources. Saarthi lists each server's tools, the user picks which
ones it may use, and questions are then answered with them (router API
track, app/services/api_services.py).
"""
from flask import Blueprint, jsonify, render_template, request
from flask_jwt_extended import jwt_required

from app import limiter
from app.services import mcp_connector_service as connectors
from app.services.audit_service import log_event
from app.utils.auth_helpers import get_current_user

bp = Blueprint('mcp_connectors', __name__)


@bp.route('/api_connectors/mcp_servers')
def mcp_servers_page():
    return render_template('api_connectors/mcp_servers.html')


def _user_or_401():
    user = get_current_user()
    if user is None:
        return None, (jsonify({'status': 'error', 'message': 'Authentication required'}), 401)
    return user, None


def _error(e, status=400):
    return jsonify({'status': 'error', 'message': str(e)}), status


def _audit(user, action, connector):
    info = connector if isinstance(connector, dict) else connector.to_dict()
    log_event(action, company_code=user.company_code, user_id=user.id, resource_type='mcp',
              resource_id=info['id'], details={'name': info['name'], 'server_url': info['server_url']},
              ip_address=request.remote_addr)


@bp.route('/api/mcp-connectors', methods=['GET'])
@jwt_required()
def list_mcp_connectors():
    user, error = _user_or_401()
    if error:
        return error
    items = []
    for c in connectors.visible_connectors(user.id, active_only=False):
        item = c.to_dict()
        item['can_edit'] = connectors.can_edit(user, c)
        items.append(item)
    return jsonify({'status': 'success', 'connectors': items})


@bp.route('/api/mcp-connectors/test', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def test_mcp_connector():
    """Connect with the form's values and list the server's tools, saving nothing."""
    user, error = _user_or_401()
    if error:
        return error
    data = request.get_json(silent=True) or {}
    existing = None
    try:
        if data.get('id'):
            existing = connectors.get_editable(user, int(data['id']))
        discovery = connectors.test_connection(data, existing=existing)
    except (connectors.McpConnectorError, ValueError) as e:
        return _error(e)
    count = len(discovery['tools'])
    server = discovery['server_info'].get('name') or 'The server'
    return jsonify({'status': 'success', 'message': f"Connected. {server} offers {count} tool{'s' if count != 1 else ''}.",
                    **discovery})


@bp.route('/api/mcp-connectors', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def create_mcp_connector():
    user, error = _user_or_401()
    if error:
        return error
    try:
        connector = connectors.save(user, request.get_json(silent=True) or {})
    except connectors.McpConnectorError as e:
        return _error(e)
    _audit(user, 'mcp_connector_saved', connector)
    return jsonify({'status': 'success', 'message': f"'{connector.name}' was saved.",
                    'connector': connector.to_dict()}), 201


@bp.route('/api/mcp-connectors/<int:connector_id>', methods=['PUT'])
@jwt_required()
@limiter.limit("20 per minute")
def update_mcp_connector(connector_id):
    """Change the connection details (reconnects and re-lists the tools)."""
    user, error = _user_or_401()
    if error:
        return error
    try:
        connector = connectors.save(user, request.get_json(silent=True) or {}, connector_id=connector_id)
    except connectors.McpConnectorError as e:
        return _error(e)
    _audit(user, 'mcp_connector_saved', connector)
    return jsonify({'status': 'success', 'message': f"'{connector.name}' was updated.",
                    'connector': connector.to_dict()})


@bp.route('/api/mcp-connectors/<int:connector_id>', methods=['PATCH'])
@jwt_required()
def patch_mcp_connector(connector_id):
    """Turn tools on/off or the server Active/Inactive."""
    user, error = _user_or_401()
    if error:
        return error
    try:
        connector = connectors.update_settings(user, connector_id, request.get_json(silent=True) or {})
    except connectors.McpConnectorError as e:
        return _error(e, 404 if 'not found' in str(e) else 400)
    return jsonify({'status': 'success', 'connector': connector.to_dict()})


@bp.route('/api/mcp-connectors/<int:connector_id>/sync', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def sync_mcp_connector(connector_id):
    user, error = _user_or_401()
    if error:
        return error
    try:
        connector = connectors.sync(user, connector_id)
    except connectors.McpConnectorError as e:
        return _error(e)
    return jsonify({'status': 'success', 'message': f"'{connector.name}' was synced.",
                    'connector': connector.to_dict()})


@bp.route('/api/mcp-connectors/<int:connector_id>', methods=['DELETE'])
@jwt_required()
def delete_mcp_connector(connector_id):
    user, error = _user_or_401()
    if error:
        return error
    try:
        connector = connectors.delete(user, connector_id)
    except connectors.McpConnectorError as e:
        return _error(e, 404)
    _audit(user, 'mcp_connector_deleted', connector)
    return jsonify({'status': 'success', 'message': f"'{connector['name']}' was removed."})
