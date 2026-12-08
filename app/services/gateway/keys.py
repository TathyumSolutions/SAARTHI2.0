"""
Saarthi Gateway API keys: create, verify, list and revoke.

Key format: "sg_" + 43 url-safe characters (32 random bytes). Only the
SHA-256 hash is stored - a key has 256 bits of entropy, so a fast hash is
the standard choice (unlike passwords, nothing is gained from a slow one).
The first 11 characters are kept as a display prefix and to narrow the
lookup before the constant-time hash comparison.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Iterable, List, Optional

from app import db
from app.models.gateway_api_key import ALL_SCOPES, GatewayApiKey
from app.models.user import STATUS_ACTIVE, User

KEY_PREFIX = "sg_"
_DISPLAY_PREFIX_LEN = len(KEY_PREFIX) + 8
MAX_KEYS_PER_USER = 25
MAX_EXPIRY_DAYS = 730


class GatewayKeyError(ValueError):
    """A key request that can't be honoured (bad input or a limit hit)."""


@dataclass(frozen=True)
class GatewayPrincipal:
    """Who a verified Gateway request acts as."""
    user: User
    api_key: Optional[GatewayApiKey]  # None when authenticated by a login token

    def has_scope(self, scope: str) -> bool:
        # A signed-in user calling the API from the app has every scope.
        return self.api_key is None or self.api_key.has_scope(scope)


def hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def looks_like_gateway_key(token: Optional[str]) -> bool:
    return bool(token) and token.startswith(KEY_PREFIX)


def _clean_scopes(scopes: Optional[Iterable[str]]) -> List[str]:
    if scopes is None:
        return list(ALL_SCOPES)
    chosen = [s for s in ALL_SCOPES if s in set(scopes)]
    if not chosen:
        raise GatewayKeyError(f"Choose at least one scope: {', '.join(ALL_SCOPES)}.")
    return chosen


def create_key(user: User, name: str, scopes: Optional[Iterable[str]] = None,
               expires_in_days: Optional[int] = None) -> tuple[GatewayApiKey, str]:
    """Creates a key for `user`. Returns (row, raw_key); the raw key is
    never stored and can't be shown again."""
    name = (name or "").strip()
    if not name:
        raise GatewayKeyError("Give the key a name.")
    if len(name) > 100:
        raise GatewayKeyError("Key name must be 100 characters or fewer.")

    expires_at = None
    if expires_in_days not in (None, "", 0):
        try:
            days = int(expires_in_days)
        except (TypeError, ValueError):
            raise GatewayKeyError("Expiry must be a whole number of days.")
        if days < 1 or days > MAX_EXPIRY_DAYS:
            raise GatewayKeyError(f"Expiry must be between 1 and {MAX_EXPIRY_DAYS} days.")
        expires_at = datetime.utcnow() + timedelta(days=days)

    active = GatewayApiKey.query.filter_by(user_id=user.id, revoked_at=None).count()
    if active >= MAX_KEYS_PER_USER:
        raise GatewayKeyError(f"You can have at most {MAX_KEYS_PER_USER} keys. Revoke one first.")

    raw_key = KEY_PREFIX + secrets.token_urlsafe(32)
    row = GatewayApiKey(
        user_id=user.id,
        company_code=user.company_code,
        name=name,
        key_prefix=raw_key[:_DISPLAY_PREFIX_LEN],
        key_hash=hash_key(raw_key),
        scopes=_clean_scopes(scopes),
        expires_at=expires_at,
    )
    db.session.add(row)
    db.session.commit()
    return row, raw_key


def list_keys(user: User) -> List[GatewayApiKey]:
    return (GatewayApiKey.query.filter_by(user_id=user.id)
            .order_by(GatewayApiKey.created_at.desc()).all())


def revoke_key(user: User, key_id: int) -> Optional[GatewayApiKey]:
    """Revokes one of the user's own keys. None if it isn't theirs."""
    row = GatewayApiKey.query.filter_by(id=key_id, user_id=user.id).first()
    if row is None:
        return None
    if row.revoked_at is None:
        row.revoked_at = datetime.utcnow()
        db.session.commit()
    return row


def verify_key(raw_key: Optional[str], channel: str) -> Optional[GatewayPrincipal]:
    """The principal a raw key acts as, or None if the key is unknown,
    revoked, expired, its user is not active, or that user has the
    Gateway turned off. Records the key's last use."""
    if not looks_like_gateway_key(raw_key):
        return None
    digest = hash_key(raw_key)
    candidates = GatewayApiKey.query.filter_by(key_prefix=raw_key[:_DISPLAY_PREFIX_LEN]).all()
    row = next((c for c in candidates if hmac.compare_digest(c.key_hash, digest)), None)
    if row is None or row.is_revoked or row.is_expired:
        return None

    user = db.session.get(User, row.user_id)
    if user is None or user.status != STATUS_ACTIVE or not user.gateway_enabled:
        return None

    try:
        row.last_used_at = datetime.utcnow()
        row.last_used_channel = channel
        db.session.commit()
    except Exception:
        db.session.rollback()
    return GatewayPrincipal(user=user, api_key=row)
