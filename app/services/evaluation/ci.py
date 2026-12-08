"""CI tokens: a pipeline starts a run with a token and polls until it passes
or fails. Only a SHA-256 hash of the token is stored; the token itself is
shown once, when it is created."""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime
from typing import Optional, Tuple

PREFIX = "sev_"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create(scope, name: str) -> Tuple[object, str]:
    from app import db
    from app.models.evaluation import EvalCIToken
    token = PREFIX + secrets.token_urlsafe(32)
    row = EvalCIToken(scope_key=scope.key, name=(name or "CI").strip()[:120], token_hash=_hash(token),
                      prefix=token[:10], created_by=scope.user.id)
    db.session.add(row)
    db.session.commit()
    return row, token


def verify(token: Optional[str]):
    """The active token row for a presented token, or None."""
    from app import db
    from app.models.evaluation import EvalCIToken
    if not token or not token.startswith(PREFIX):
        return None
    row = EvalCIToken.query.filter_by(token_hash=_hash(token), revoked=False).first()
    if row is not None:
        row.last_used_at = datetime.utcnow()
        db.session.commit()
    return row


def scope_of(row):
    """The scope a CI token acts in: its creator, in the token's company."""
    from app.models.user import User

    from .access import resolve
    user = User.query.get(row.created_by)
    if user is None or getattr(user, "status", "active") != "active":
        return None
    return resolve(user, row.scope_key)


def public(row) -> dict:
    return {"id": row.id, "name": row.name, "prefix": row.prefix, "revoked": row.revoked,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None}
