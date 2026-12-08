"""
MCP Servers as data sources - register, sync, enable tools, delete, and
work out which servers a user's questions may use.

The protocol work (connecting, listing and calling tools) lives in
app/services/mcp_client_service.py; this module is the bookkeeping around
the McpConnector rows.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from app import db
from app.models.mcp_connector import AUTH_API_KEY, AUTH_NONE, AUTH_TYPES, McpConnector
from app.models.resource_mapping import ResourceMapping
from app.models.resource_scope import visibility_filter
from app.services import mcp_client_service
from app.utils.crypto import decrypt, encrypt

RESOURCE_TYPE = 'mcp'
MAX_NAME_CHARS = 100


class McpConnectorError(ValueError):
    """A request that can't be honoured, with a message fit for the user."""


def visible_connectors(user_id: int, chat_session_id=None, active_only: bool = True) -> List[McpConnector]:
    """MCP servers this user's questions may use: their own plus any
    granted to them through Resource Mapping."""
    granted = {m.resource_id for m in ResourceMapping.query.filter_by(user_id=user_id, resource_type=RESOURCE_TYPE)}
    query = McpConnector.query.filter(visibility_filter(McpConnector, user_id, granted, chat_session_id))
    if active_only:
        query = query.filter(McpConnector.status == 'Active')
    return query.order_by(McpConnector.name).all()


def can_edit(user, connector: McpConnector) -> bool:
    return connector.created_by_user_id == user.id or (
        user.role == 'admin' and connector.company_code is not None and connector.company_code == user.company_code
    )


def _clean_auth(data: Dict[str, Any]) -> tuple[str, Optional[str]]:
    auth_type = data.get('auth_type') or AUTH_NONE
    if auth_type not in AUTH_TYPES:
        raise McpConnectorError(f"Authentication must be one of: {', '.join(AUTH_TYPES)}.")
    auth_header = (data.get('auth_header') or '').strip() or None
    if auth_type == AUTH_API_KEY and auth_header and not auth_header.replace('-', '').replace('_', '').isalnum():
        raise McpConnectorError("The API key header name may only contain letters, digits, '-' and '_'.")
    return auth_type, auth_header


def test_connection(data: Dict[str, Any], existing: Optional[McpConnector] = None) -> Dict[str, Any]:
    """Connects with the form's values (falling back to the saved token
    when editing and none was typed) and lists the server's tools."""
    auth_type, auth_header = _clean_auth(data)
    token = data.get('auth_token') or (decrypt(existing.auth_token) if existing and existing.auth_token else None)
    server_url = (data.get('server_url') or '').strip()
    try:
        return mcp_client_service.discover(server_url, auth_type, auth_header, token)
    except mcp_client_service.McpClientError as e:
        raise McpConnectorError(str(e)) from e


def _apply_discovery(connector: McpConnector, discovery: Dict[str, Any],
                     enabled: Optional[Iterable[str]]) -> None:
    names = [t['name'] for t in discovery['tools']]
    if enabled is None:
        # New connector: every tool on. Re-sync: keep what was chosen,
        # and turn on tools that are new since the last sync.
        previous_names = {t.get('name') for t in (connector.tools_snapshot or [])}
        previous_enabled = set(connector.enabled_tools or []) if connector.tools_snapshot else set(names)
        chosen = [n for n in names if n in previous_enabled or n not in previous_names]
    else:
        wanted = set(enabled)
        chosen = [n for n in names if n in wanted]
    connector.tools_snapshot = discovery['tools']
    connector.enabled_tools = chosen
    connector.server_info = discovery['server_info']
    connector.last_synced_at = datetime.utcnow()


def save(user, data: Dict[str, Any], connector_id: Optional[int] = None) -> McpConnector:
    """Creates or updates a connector. Always connects first: a server that
    can't be reached or listed is not saved."""
    name = (data.get('name') or '').strip()
    server_url = (data.get('server_url') or '').strip()
    description = (data.get('description') or '').strip()
    if not name or not server_url:
        raise McpConnectorError("Name and server URL are required.")
    if len(name) > MAX_NAME_CHARS:
        raise McpConnectorError(f"Name must be {MAX_NAME_CHARS} characters or fewer.")
    if not description:
        raise McpConnectorError("Add a description: Saarthi uses it to decide when to use this server.")

    connector = None
    if connector_id is not None:
        connector = db.session.get(McpConnector, connector_id)
        if connector is None or not can_edit(user, connector):
            raise McpConnectorError("MCP server not found.")
    clash = McpConnector.query.filter(McpConnector.name == name).first()
    if clash is not None and clash is not connector:
        raise McpConnectorError(f"An MCP server named '{name}' already exists.")

    auth_type, auth_header = _clean_auth(data)
    discovery = test_connection(data, existing=connector)

    if connector is None:
        connector = McpConnector(company_code=user.company_code, created_by_user_id=user.id)
        db.session.add(connector)
    connector.name = name
    connector.server_url = server_url
    connector.description = description
    connector.auth_type = auth_type
    connector.auth_header = auth_header if auth_type == AUTH_API_KEY else None
    new_token = data.get('auth_token') or ''
    if auth_type == AUTH_NONE:
        connector.auth_token = None
    elif new_token:
        connector.auth_token = encrypt(new_token)
    _apply_discovery(connector, discovery, data.get('enabled_tools'))
    db.session.commit()
    return connector


def get_editable(user, connector_id: int) -> McpConnector:
    connector = db.session.get(McpConnector, connector_id)
    if connector is None or not can_edit(user, connector):
        raise McpConnectorError("MCP server not found.")
    return connector


def sync(user, connector_id: int) -> McpConnector:
    """Re-lists the server's tools (new tools are turned on)."""
    connector = get_editable(user, connector_id)
    token = decrypt(connector.auth_token) if connector.auth_token else None
    try:
        discovery = mcp_client_service.discover(connector.server_url, connector.auth_type,
                                                connector.auth_header, token)
    except mcp_client_service.McpClientError as e:
        raise McpConnectorError(str(e)) from e
    _apply_discovery(connector, discovery, None)
    db.session.commit()
    return connector


def update_settings(user, connector_id: int, data: Dict[str, Any]) -> McpConnector:
    """Turns tools on/off and the server Active/Inactive, without reconnecting."""
    connector = get_editable(user, connector_id)
    if 'enabled_tools' in data:
        wanted = data.get('enabled_tools')
        if not isinstance(wanted, list):
            raise McpConnectorError("enabled_tools must be a list of tool names.")
        known = [t.get('name') for t in (connector.tools_snapshot or [])]
        connector.enabled_tools = [n for n in known if n in set(wanted)]
    if 'status' in data:
        if data['status'] not in ('Active', 'Inactive'):
            raise McpConnectorError("status must be Active or Inactive.")
        connector.status = data['status']
    db.session.commit()
    return connector


def delete(user, connector_id: int) -> Dict[str, Any]:
    """Removes a connector (and its grants). Returns what it was."""
    connector = get_editable(user, connector_id)
    snapshot = connector.to_dict()
    ResourceMapping.query.filter_by(resource_type=RESOURCE_TYPE, resource_id=connector.id).delete()
    db.session.delete(connector)
    db.session.commit()
    return snapshot
