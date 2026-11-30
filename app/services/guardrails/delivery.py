"""
PII masking for result rows that leave Saarthi outside a chat answer -
scheduled alert / subscription emails and their Excel attachments.

Applied after an alert's rule has been evaluated on the real values, so
masking never changes whether an alert fires - only what the email shows.
Follows the same policy as chat tables: Guardrails enabled, Enforce mode,
"Apply to Alerts & Subscriptions", PII ticked with "result tables and
Excel exports" ticked.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .context import GuardContext
from .detectors.pii import column_pii_type
from .masking import mask_table
from .policy import load_policy, scope_for


def mask_rows_for_delivery(company_code: Optional[str], user_id: Optional[int], rows: List[Dict[str, Any]],
                           evaluation: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
    policy = load_policy(scope_for(company_code, user_id))
    general, pii = policy["general"], policy["pii"]
    if (not general["enabled"] or general["monitor_mode"] or not general["apply_to"]["alerts"]
            or not pii["enabled"] or not pii["apply"]["tables"]):
        return rows, evaluation
    ctx = GuardContext(scope_for(company_code, user_id), policy)

    def column_type(name):
        if not pii["apply"]["pii_columns"]:
            return None
        label = column_pii_type(name)
        entity = pii["entities"].get(label) if label else None
        return label if entity and entity["enabled"] and entity["action"] != "allow" else None

    masked_rows, _, _ = mask_table(rows, ctx.detect_pii, column_type)
    if evaluation and evaluation.get("triggered_rows"):
        evaluation = {**evaluation,
                      "triggered_rows": mask_table(evaluation["triggered_rows"], ctx.detect_pii, column_type)[0]}
    return masked_rows, evaluation


def mask_rows_for_job(job, rows, evaluation=None):
    """mask_rows_for_delivery for a ScheduledJob (looks up its owner's company)."""
    try:
        from app.models.user import User
        from app import db
        owner = db.session.get(User, job.user_id) if getattr(job, "user_id", None) else None
        return mask_rows_for_delivery(getattr(owner, "company_code", None), getattr(job, "user_id", None),
                                      rows, evaluation)
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not mask scheduled-job rows: {e}")
        return rows, evaluation
