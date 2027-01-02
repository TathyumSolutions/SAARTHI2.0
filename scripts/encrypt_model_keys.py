"""Encrypts model API keys saved before encryption was added.

Needs ENCRYPTION_KEY set to the same value the app uses. Safe to re-run:
keys that are already encrypted are left alone.

    python scripts/encrypt_model_keys.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app, db
from app.models.model_config import ModelConfiguration
from app.utils import crypto


def encrypt_saved_keys() -> int:
    changed = 0
    for row in ModelConfiguration.query.all():
        settings = row.settings if isinstance(row.settings, dict) else {}
        stored = settings.get("custom_key")
        if stored and crypto.decrypt(stored) == stored:   # still plain text
            row.settings = ModelConfiguration.protect_key(settings)
            changed += 1
    db.session.commit()
    return changed


if __name__ == "__main__":
    if not os.getenv("ENCRYPTION_KEY"):
        sys.exit("Set ENCRYPTION_KEY first (see app/utils/crypto.py).")
    with create_app(os.getenv("FLASK_ENV", "development")).app_context():
        print(f"Encrypted {encrypt_saved_keys()} key(s).")
