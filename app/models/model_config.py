"""
Model Configuration Model - per-user LLM pipeline settings.
"""
from app import db
from app.utils.crypto import decrypt, encrypt
from datetime import datetime


class ModelConfiguration(db.Model):
    __bind_key__ = 'workspace'
    __tablename__ = 'model_configurations'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    model = db.Column(db.String(100), nullable=False)
    provider = db.Column(db.String(50), nullable=False)
    settings = db.Column(db.JSON, default={})

    company_code = db.Column(db.String(50), nullable=True, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Settings that hold a secret: never sent back to the browser. The server
    # reads them from the saved row when it calls the model.
    SECRET_SETTINGS = ("custom_key",)

    @staticmethod
    def protect_key(settings: dict) -> dict:
        """Settings ready to store, with the API key encrypted. An already
        encrypted key is left alone; readers use crypto.decrypt(), which also
        accepts keys saved in plain text before encryption was added."""
        key = (settings or {}).get("custom_key")
        if key and decrypt(key) == key:
            settings = {**settings, "custom_key": encrypt(key)}
        return settings

    def public_settings(self):
        settings = dict(self.settings) if isinstance(self.settings, dict) else {}
        for key in self.SECRET_SETTINGS:
            if key in settings:
                settings[f"has_{key}"] = bool(settings.pop(key))
        return settings

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "model": self.model,
            "provider": self.provider,
            "settings": self.public_settings(),
            "company_code": self.company_code,
            "user_id": self.user_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None
        }
