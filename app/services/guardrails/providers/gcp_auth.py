"""
Access tokens for Google Cloud REST APIs: from the service-account JSON
saved on the provider (encrypted), or Application Default Credentials
when none is saved. Needs google-auth (pip install google-auth).
"""
from __future__ import annotations

import json
import threading
import time
from typing import Dict, Tuple

from .base import ProviderError

_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
_tokens: Dict[str, Tuple[str, float]] = {}
_lock = threading.Lock()


def access_token(service_account_json: str) -> str:
    cache_key = str(hash(service_account_json or "adc"))
    with _lock:
        cached = _tokens.get(cache_key)
        if cached and cached[1] - time.time() > 60:
            return cached[0]
    try:
        import google.auth
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account
    except ImportError as e:
        raise ProviderError("Google Cloud providers need the google-auth package (pip install google-auth).") from e
    try:
        if service_account_json and service_account_json.strip():
            info = json.loads(service_account_json)
            credentials = service_account.Credentials.from_service_account_info(info, scopes=_SCOPES)
        else:
            credentials, _ = google.auth.default(scopes=_SCOPES)
        credentials.refresh(Request())
    except json.JSONDecodeError as e:
        raise ProviderError("The service-account JSON is not valid JSON.") from e
    except Exception as e:
        raise ProviderError(f"Google Cloud authentication failed: {str(e)[:200]}") from e
    expiry = credentials.expiry.timestamp() if getattr(credentials, "expiry", None) else time.time() + 1800
    with _lock:
        _tokens[cache_key] = (credentials.token, expiry)
    return credentials.token
