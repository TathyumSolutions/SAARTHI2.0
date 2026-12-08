"""
Gateway API Key - a personal key that lets an outside system use Saarthi
as a service (Settings > Saarthi Gateway), over the REST API
(/api/v1/*) or the MCP server.

A key always acts as the user who created it: it sees exactly the data
sources that user can see, and nothing more. The key itself is never
stored - only its SHA-256 hash and a short display prefix - so it is
shown once, at creation, and cannot be read back afterwards.
"""
from datetime import datetime

from app import db

# What a key may do. 'query' asks questions, 'read' lists/describes data
# sources and reads result rows, 'export' downloads results as Excel.
SCOPE_QUERY = 'query'
SCOPE_READ = 'read'
SCOPE_EXPORT = 'export'
ALL_SCOPES = (SCOPE_QUERY, SCOPE_READ, SCOPE_EXPORT)


class GatewayApiKey(db.Model):
    __bind_key__ = 'core'
    __tablename__ = 'gateway_api_keys'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    company_code = db.Column(db.String(50), nullable=True, index=True)

    name = db.Column(db.String(100), nullable=False)
    # First characters of the key ("sg_" + 8 chars) - shown in the UI so a
    # key can be recognised, and used to find the row before the hash check.
    key_prefix = db.Column(db.String(16), nullable=False, index=True)
    key_hash = db.Column(db.String(64), nullable=False, unique=True)

    scopes = db.Column(db.JSON, nullable=False, default=lambda: list(ALL_SCOPES))

    expires_at = db.Column(db.DateTime, nullable=True)
    last_used_at = db.Column(db.DateTime, nullable=True)
    last_used_channel = db.Column(db.String(10), nullable=True)  # 'API' | 'MCP'
    revoked_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def is_revoked(self) -> bool:
        return self.revoked_at is not None

    @property
    def is_expired(self) -> bool:
        return self.expires_at is not None and self.expires_at <= datetime.utcnow()

    @property
    def status(self) -> str:
        if self.is_revoked:
            return 'revoked'
        if self.is_expired:
            return 'expired'
        return 'active'

    def has_scope(self, scope: str) -> bool:
        return scope in (self.scopes or [])

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'key_prefix': self.key_prefix,
            'scopes': list(self.scopes or []),
            'status': self.status,
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'last_used_at': self.last_used_at.isoformat() if self.last_used_at else None,
            'last_used_channel': self.last_used_channel,
            'revoked_at': self.revoked_at.isoformat() if self.revoked_at else None,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
