"""
Guardrail Usage Model - one row per tenant, day, check, stage and engine:
how many times the check ran and the tokens it scanned or spent, for the
token figures on Governance > Security Guardrails.

A rollup rather than one row per check keeps the table small however
busy the tenant is. check="__questions__" counts guarded questions, so
per-question averages can be worked out.
"""
from datetime import datetime

from app import db


class GuardrailUsage(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'guardrail_usage'
    __table_args__ = (db.UniqueConstraint('scope_key', 'day', 'check_name', 'stage', 'engine',
                                          name='uq_guardrail_usage_bucket'),)

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, index=True)
    check_name = db.Column(db.String(50), nullable=False)
    stage = db.Column(db.String(10), nullable=False)
    engine = db.Column(db.String(40), nullable=False)
    calls = db.Column(db.Integer, nullable=False, default=0)
    tokens_in = db.Column(db.BigInteger, nullable=False, default=0)
    tokens_out = db.Column(db.BigInteger, nullable=False, default=0)
    latency_ms_total = db.Column(db.BigInteger, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
