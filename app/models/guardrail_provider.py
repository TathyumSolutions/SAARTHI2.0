"""
Guardrail Provider Model - a tenant's connection to an external guardrail
service (AWS Bedrock Guardrails, Azure AI Content Safety, GCP Model Armor,
...). Non-secret settings (region, endpoint, guardrail ID, ...) live in
`config`; keys, secrets and service-account JSON live in `secrets_enc`,
encrypted at rest with app/utils/crypto.py and never returned by the API.
"""
from datetime import datetime

from app import db


class GuardrailProvider(db.Model):
    __bind_key__ = 'core'
    __tablename__ = 'guardrail_providers'
    __table_args__ = (db.UniqueConstraint('scope_key', 'provider_type', name='uq_guardrail_provider_scope_type'),)

    id = db.Column(db.Integer, primary_key=True)
    scope_key = db.Column(db.String(80), nullable=False, index=True)
    provider_type = db.Column(db.String(40), nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False)
    config = db.Column(db.JSON, nullable=False, default=dict)
    secrets_enc = db.Column(db.Text, nullable=True)
    last_test_status = db.Column(db.String(20), nullable=True)   # 'ok' | 'error'
    last_test_message = db.Column(db.Text, nullable=True)
    last_tested_at = db.Column(db.DateTime, nullable=True)
    updated_by = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
