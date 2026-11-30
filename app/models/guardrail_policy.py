"""
Guardrail Policy Model - one Guardrails & Governance policy per tenant.

A tenant is a company (scope_key = company_code) or, for an individual
account with no company, that single user (scope_key = "user:<id>").
The policy itself is a JSON document whose shape and defaults live in
app/services/guardrails/policy.py - stored whole so new options can be
added without a schema change; missing keys fall back to defaults.
"""
from datetime import datetime

from app import db


class GuardrailPolicy(db.Model):
    __bind_key__ = 'core'
    __tablename__ = 'guardrail_policies'

    scope_key = db.Column(db.String(80), primary_key=True)
    policy = db.Column(db.JSON, nullable=False, default=dict)
    version = db.Column(db.Integer, nullable=False, default=1)
    updated_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'scope_key': self.scope_key,
            'policy': self.policy or {},
            'version': self.version,
            'updated_by': self.updated_by,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None,
        }
