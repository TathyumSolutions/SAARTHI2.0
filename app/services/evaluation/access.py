"""Tenancy for Governance > Evaluators.

A company admin works only on their own company (scope = company code, or
"user:<id>" for an individual account). A superadmin may pass
?company=<code> to work on any company; every write they make there is
audit-logged. Pipeline runs execute as a user of the scope - the acting
admin in their own company, or that company's first active admin when a
superadmin works on another company - so the run sees that company's data
sources, models and guardrail policy.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.services.guardrails.policy import scope_for
from app.utils.decorators import is_superadmin


class AccessError(Exception):
    def __init__(self, message: str, status: int = 403):
        super().__init__(message)
        self.status = status


@dataclass
class Scope:
    key: str
    company_code: Optional[str]
    user: object            # the signed-in admin
    superadmin: bool
    cross_company: bool     # a superadmin acting on another company

    @property
    def user_id(self) -> int:
        return self.user.id


def resolve(user, company: Optional[str] = None) -> Scope:
    sa = is_superadmin(user)
    own = scope_for(user.company_code, user.id)
    company = (company or "").strip()
    if not company or company == own:
        return Scope(own, user.company_code, user, sa, False)
    if not sa:
        raise AccessError("You can only work on your own company's evaluations.")
    from app.models.company import Company
    from app import db
    if company.startswith("user:"):
        return Scope(company, None, user, sa, True)
    if db.session.get(Company, company) is None:
        raise AccessError(f"Company {company} not found.", 404)
    return Scope(company, company, user, sa, True)


def audit(scope: Scope, action: str, resource_type: str, resource_id=None, details=None) -> None:
    """Every write is logged; for superadmins on another company the entry
    says so."""
    from app.services.audit_service import log_event
    info = dict(details or {})
    if scope.cross_company:
        info["cross_company"] = True
        info["acting_superadmin"] = scope.user.email
    log_event(f"evaluation.{action}", company_code=scope.company_code or scope.user.company_code,
              user_id=scope.user.id, resource_type=resource_type,
              resource_id=str(resource_id) if resource_id is not None else None, details=info)


def pipeline_user(scope: Scope):
    """The user the pipeline runs as for this scope."""
    from app.models.user import User
    if not scope.cross_company:
        return scope.user
    if scope.key.startswith("user:"):
        user = User.query.get(int(scope.key.split(":", 1)[1]))
    else:
        user = (User.query.filter_by(company_code=scope.company_code, role="admin", status="active")
                .order_by(User.id).first())
    if user is None:
        raise AccessError("That company has no active admin to run its pipeline as.", 409)
    return user


def can_edit_builtin(scope: Scope) -> bool:
    return scope.superadmin
