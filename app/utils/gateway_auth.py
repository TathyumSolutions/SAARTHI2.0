"""
Authentication for the Saarthi Gateway REST API (/api/v1/*).

A request is accepted with either:
- a Gateway API key: `Authorization: Bearer sg_...` (outside systems), or
- the app's own login token (the signed-in user trying the API from the
  Settings page, and existing callers of /api/v1/chat).

The principal it acts as is put on `flask.g.gateway_principal`.
"""
from __future__ import annotations

import os
from functools import wraps
from typing import Optional

from flask import g, jsonify, request
from flask_jwt_extended import verify_jwt_in_request
from flask_limiter.util import get_remote_address

from app.services.gateway.keys import GatewayPrincipal, looks_like_gateway_key, verify_key

# Requests per key (or per IP for login-token callers). Override with
# GATEWAY_RATE_LIMIT, in Flask-Limiter syntax, e.g. "120 per minute".
GATEWAY_RATE_LIMIT = os.getenv("GATEWAY_RATE_LIMIT", "60 per minute")


def bearer_token() -> Optional[str]:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return token.strip() or None


def gateway_rate_key() -> str:
    """Flask-Limiter key: the API key's prefix, so every caller of one key
    shares one budget wherever it calls from; the IP otherwise."""
    token = bearer_token()
    if looks_like_gateway_key(token):
        return f"gw:{token[:11]}"
    return get_remote_address()


def _unauthorized(message: str):
    response = jsonify({"error": message})
    response.status_code = 401
    response.headers["WWW-Authenticate"] = 'Bearer realm="Saarthi Gateway"'
    return response


def gateway_auth_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = bearer_token()
        if looks_like_gateway_key(token):
            principal = verify_key(token, channel="API")
            if principal is None:
                return _unauthorized(
                    "Invalid API key. It may be revoked or expired, or Saarthi Gateway "
                    "is turned off for its owner (Settings > Saarthi Gateway)."
                )
        else:
            try:
                verify_jwt_in_request()
            except Exception:
                return _unauthorized("Authentication required: send a Saarthi Gateway API key as a Bearer token.")
            from app.utils.auth_helpers import get_current_user
            user = get_current_user()
            if user is None:
                return _unauthorized("Authentication required.")
            principal = GatewayPrincipal(user=user, api_key=None)
        g.gateway_principal = principal
        return fn(*args, **kwargs)

    return wrapper


def current_principal() -> GatewayPrincipal:
    return g.gateway_principal
