"""
Guardrail Event Model - one row per guardrail finding (a PII hit, a
blocked question, an answer that failed the numeric fact check, ...).
Feeds the Violations log on the Guardrails & Governance page, repeat
offender detection, and admin notifications. Text excerpts stored here
are already PII-masked.
"""
from datetime import datetime

from app import db


class GuardrailEvent(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'guardrail_events'

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    company_code = db.Column(db.String(50), nullable=True, index=True)
    user_id = db.Column(db.Integer, nullable=True, index=True)
    session_id = db.Column(db.String(100), nullable=True)
    query_code = db.Column(db.String(50), nullable=True, index=True)
    channel = db.Column(db.String(20), nullable=True)      # chat | api | alerts
    stage = db.Column(db.String(10), nullable=False)       # input | output
    check_name = db.Column(db.String(50), nullable=False, index=True)
    engine = db.Column(db.String(40), nullable=True)
    action = db.Column(db.String(20), nullable=False, index=True)  # allow | warn | mask | regenerate | block
    enforced = db.Column(db.Boolean, nullable=False, default=True)  # False in Monitor mode
    detail = db.Column(db.JSON, nullable=True)
    excerpt = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)

    def to_dict(self):
        return {
            'id': self.id,
            'company_code': self.company_code,
            'user_id': self.user_id,
            'session_id': self.session_id,
            'query_code': self.query_code,
            'channel': self.channel,
            'stage': self.stage,
            'check_name': self.check_name,
            'engine': self.engine,
            'action': self.action,
            'enforced': self.enforced,
            'detail': self.detail or {},
            'excerpt': self.excerpt,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }
