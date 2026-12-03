"""
SharePoint Account Model - one Microsoft 365 sign-in per Saarthi user,
used by the Files page to browse and import SharePoint documents.

Holds the user's MSAL token cache (refresh token included) encrypted at
rest, plus - while a sign-in is in progress - the pending MSAL auth code
flow, keyed by its OAuth `state` so the callback (which arrives without a
Saarthi JWT, as a browser redirect from Microsoft) can be matched back to
the user who started it. Stored in the database rather than in process
memory so it works across gunicorn workers.
"""
from datetime import datetime, timezone

from app import db


def _utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SharePointAccount(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'sharepoint_accounts'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, unique=True, nullable=False, index=True)
    company_code = db.Column(db.String(50), nullable=True, index=True)

    # Encrypted (app/utils/crypto.py) serialized msal.SerializableTokenCache.
    token_cache = db.Column(db.Text, nullable=True)
    account_name = db.Column(db.String(255), nullable=True)
    account_username = db.Column(db.String(255), nullable=True)

    # Sign-in in progress: OAuth state + encrypted MSAL flow dict.
    pending_state = db.Column(db.String(255), nullable=True, index=True)
    pending_flow = db.Column(db.Text, nullable=True)
    pending_created_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, default=_utcnow)
    updated_at = db.Column(db.DateTime, default=_utcnow, onupdate=_utcnow)

    @property
    def is_connected(self):
        return bool(self.token_cache)
