"""
MCP Connector Model - an external MCP server registered as a data source
(Data Sources > Integrations > MCP Servers).

The server's tools are discovered when the connector is tested/synced and
kept in `tools_snapshot`, so answering a question never has to list the
server's tools again - only the tool actually chosen is called. The user
picks which discovered tools Saarthi may use (`enabled_tools`).
"""
from datetime import datetime

from app import db
from app.models.resource_scope import ResourceScopeMixin

AUTH_NONE = 'No Auth'
AUTH_BEARER = 'Bearer Token'
AUTH_API_KEY = 'API Key'
AUTH_TYPES = (AUTH_NONE, AUTH_BEARER, AUTH_API_KEY)


class McpConnector(ResourceScopeMixin, db.Model):
    __bind_key__ = 'resources'
    __tablename__ = 'mcp_connectors'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    server_url = db.Column(db.Text, nullable=False)
    auth_type = db.Column(db.String(50), nullable=False, default=AUTH_NONE)
    # Header the key is sent in when auth_type is 'API Key' (e.g. X-API-Key).
    auth_header = db.Column(db.String(100), nullable=True)
    auth_token = db.Column(db.Text, nullable=True)  # encrypted (app/utils/crypto.py)
    description = db.Column(db.Text, nullable=False, default='')

    # [{"name", "title", "description", "input_schema"}] from the last sync.
    tools_snapshot = db.Column(db.JSON, nullable=True)
    # Names of the tools from tools_snapshot Saarthi may call.
    enabled_tools = db.Column(db.JSON, nullable=True)
    server_info = db.Column(db.JSON, nullable=True)  # {"name", "version", "protocol_version"}
    last_synced_at = db.Column(db.DateTime, nullable=True)

    status = db.Column(db.String(20), default='Active')

    company_code = db.Column(db.String(50), nullable=True, index=True)
    created_by_user_id = db.Column(db.Integer, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def enabled_tool_specs(self):
        """The snapshot entries for the tools this connector may use."""
        enabled = set(self.enabled_tools or [])
        return [t for t in (self.tools_snapshot or []) if t.get('name') in enabled]

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'server_url': self.server_url,
            'auth_type': self.auth_type,
            'auth_header': self.auth_header,
            'has_token': bool(self.auth_token),
            'description': self.description,
            'tools': self.tools_snapshot or [],
            'enabled_tools': self.enabled_tools or [],
            'server_info': self.server_info,
            'last_synced_at': self.last_synced_at.isoformat() if self.last_synced_at else None,
            'status': self.status,
            'company_code': self.company_code,
            'created_by_user_id': self.created_by_user_id,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
