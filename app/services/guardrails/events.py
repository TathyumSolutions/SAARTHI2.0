"""
Guardrail events: the violations log, admin email alerts, repeat-offender
detection and retention clean-up. Every write is best-effort - a logging
failure never breaks the answer it rides alongside.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from .findings import CheckResult
from .masking import excerpt

_PURGE_INTERVAL_SECONDS = 3600
_last_purge: Dict[str, float] = {}
_purge_lock = threading.Lock()


def record(results: List[CheckResult], *, scope_key: str, company_code: Optional[str], user_id: Optional[int],
           session_id: Any, channel: str, enforced: bool, text_by_stage: Dict[str, str],
           query_code: Optional[str] = None) -> int:
    """Stores one event per flagged check. Returns how many were stored."""
    flagged = [r for r in results if r.flagged or r.error]
    if not flagged:
        return 0
    try:
        from app import db
        from app.models.guardrail_event import GuardrailEvent
        for result in flagged:
            db.session.add(GuardrailEvent(
                scope_key=scope_key, company_code=company_code, user_id=user_id,
                session_id=str(session_id) if session_id is not None else None,
                query_code=query_code, channel=channel, stage=result.stage,
                check_name=result.check, engine=result.engine,
                action=result.action if result.flagged else "allow",
                enforced=enforced,
                detail={"findings": [f.public() for f in result.findings][:20],
                        "message": result.message, "error": result.error},
                excerpt=excerpt(text_by_stage.get(result.stage, "")),
            ))
        db.session.commit()
        return len(flagged)
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not record guardrail events: {e}")
        try:
            from app import db
            db.session.rollback()
        except Exception:
            pass
        return 0


def purge_old(scope_key: str, retention_days: int) -> None:
    """Deletes this tenant's events past the retention period (at most hourly)."""
    now = time.monotonic()
    with _purge_lock:
        if now - _last_purge.get(scope_key, 0) < _PURGE_INTERVAL_SECONDS:
            return
        _last_purge[scope_key] = now
    try:
        from app import db
        from app.models.guardrail_event import GuardrailEvent
        cutoff = datetime.utcnow() - timedelta(days=retention_days)
        GuardrailEvent.query.filter(GuardrailEvent.scope_key == scope_key,
                                    GuardrailEvent.created_at < cutoff).delete(synchronize_session=False)
        db.session.commit()
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not purge old guardrail events: {e}")


def _admin_emails(company_code: Optional[str], user_id: Optional[int]) -> List[str]:
    try:
        from app.models.user import User, ROLE_ADMIN
        if company_code:
            admins = User.query.filter_by(company_code=company_code, role=ROLE_ADMIN, status="active").all()
            return [a.email for a in admins if a.email]
        from app import db
        user = db.session.get(User, user_id) if user_id else None
        return [user.email] if user and user.email else []
    except Exception:
        return []


def _send_async(recipients: List[str], subject: str, body: str) -> None:
    def send():
        try:
            from app.services.email_service import send_email
            send_email(recipients, subject, body)
        except Exception as e:
            print(f"⚠️ [GUARDRAILS] Could not send guardrail email: {e}")
    threading.Thread(target=send, daemon=True).start()


def notify_block(policy: Dict[str, Any], results: List[CheckResult], *, user_name: str, channel: str) -> None:
    cfg = policy["notifications"]["email_on_block"]
    blocked = [r for r in results if r.action == "block"]
    if not cfg["enabled"] or not cfg["recipients"] or not blocked:
        return
    lines = [f"- {r.stage} check '{r.check}' ({r.engine}): {r.message or 'blocked'}" for r in blocked]
    body = (f"Saarthi guardrails blocked a request from {user_name} via {channel}.\n\n" + "\n".join(lines)
            + "\n\nSee Governance > Security Guardrails > Settings > Violations for details.")
    _send_async(cfg["recipients"], "Saarthi guardrails: a request was blocked", body)


def check_repeat_offender(policy: Dict[str, Any], *, scope_key: str, company_code: Optional[str],
                          user_id: Optional[int], user_name: str) -> Optional[CheckResult]:
    """Flags (once per window) a user whose questions were flagged for
    language, PII, injection or unsafe content too often."""
    cfg = policy["language"]["repeat_offenders"]
    if not cfg["enabled"] or not user_id:
        return None
    try:
        from app import db
        from app.models.guardrail_event import GuardrailEvent
        since = datetime.utcnow() - timedelta(hours=cfg["window_hours"])
        base = GuardrailEvent.query.filter(GuardrailEvent.scope_key == scope_key,
                                           GuardrailEvent.user_id == user_id,
                                           GuardrailEvent.created_at >= since)
        if base.filter(GuardrailEvent.check_name == "repeat_offender").count():
            return None
        count = base.filter(GuardrailEvent.stage == "input",
                            GuardrailEvent.action.in_(["block", "warn"])).count()
        if count < cfg["threshold"]:
            return None
        result = CheckResult(check="repeat_offender", stage="input", action="warn",
                             message=f"{count} flagged questions in the last {cfg['window_hours']} hours.")
        db.session.add(GuardrailEvent(scope_key=scope_key, company_code=company_code, user_id=user_id,
                                      stage="input", check_name="repeat_offender", engine="builtin",
                                      action="warn", enforced=True,
                                      detail={"count": count, "window_hours": cfg["window_hours"]}))
        db.session.commit()
        if cfg["notify_email"]:
            recipients = policy["notifications"]["email_on_block"]["recipients"] or _admin_emails(company_code, user_id)
            if recipients:
                _send_async(recipients, "Saarthi guardrails: repeated violations",
                            f"{user_name} had {count} questions flagged by Saarthi's guardrails in the last "
                            f"{cfg['window_hours']} hours.\n\nSee Governance > Security Guardrails > Settings > Violations.")
        return result
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Repeat-offender check failed: {e}")
        return None
