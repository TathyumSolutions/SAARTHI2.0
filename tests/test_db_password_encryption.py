"""
Database connection passwords are stored encrypted (ENCRYPTION_KEY) and
decrypted only where Saarthi connects to the database.

- Saving a connection stores ciphertext, never the password as typed.
- Editing with a blank password or the '********' shown in the list keeps
  the saved password; a new password replaces it, encrypted.
- API responses show '********'.
- Rows saved before encryption (plain text) still work: decrypt() returns
  them unchanged, and the next save encrypts them.
"""
import pytest
from cryptography.fernet import Fernet
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models import User
from app.models.database_connection import DatabaseConnection
from app.utils import crypto

PASSWORD = "s3cret-db-pass"


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(crypto, "_fernet", Fernet(Fernet.generate_key()))
    import app.services.automated_metamind as metamind
    monkeypatch.setattr(metamind, "generate_router_config", lambda *a, **k: None)  # no real database
    app = create_app('testing')
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def user(app):
    u = User(name="alice", email="alice@example.com", role="admin", status="active", email_verified=True)
    u.set_password("password123")
    db.session.add(u)
    db.session.commit()
    return u


def auth(user):
    return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}


def create(client, user, password=PASSWORD):
    return client.post('/api/databases/', headers=auth(user), json={
        "name": "Lending", "type": "PostgreSQL", "host": "localhost", "port": 5432,
        "database": "lending_demo_db", "username": "postgres", "password": password})


def test_saved_password_is_encrypted_and_never_returned(app, user):
    client = app.test_client()
    response = create(client, user)
    assert response.status_code == 201, response.json
    assert PASSWORD not in response.get_data(as_text=True)

    row = DatabaseConnection.query.one()
    assert row.password != PASSWORD
    assert crypto.decrypt(row.password) == PASSWORD

    listed = client.get('/api/databases/', headers=auth(user))
    assert listed.status_code == 200
    assert PASSWORD not in listed.get_data(as_text=True)
    assert row.password not in listed.get_data(as_text=True)


@pytest.mark.parametrize("sent", ["", "********"])
def test_editing_without_a_new_password_keeps_it(app, user, sent):
    client = app.test_client()
    create(client, user)
    row = DatabaseConnection.query.one()
    response = client.put(f'/api/databases/{row.id}', headers=auth(user),
                          json={"description": "renamed", "password": sent})
    assert response.status_code == 200, response.json
    db.session.refresh(row)
    assert crypto.decrypt(row.password) == PASSWORD


def test_a_new_password_replaces_the_old_one_encrypted(app, user):
    client = app.test_client()
    create(client, user)
    row = DatabaseConnection.query.one()
    client.put(f'/api/databases/{row.id}', headers=auth(user), json={"password": "new-pass"})
    db.session.refresh(row)
    assert row.password != "new-pass" and crypto.decrypt(row.password) == "new-pass"


def test_old_plain_text_rows_still_work():
    assert crypto.decrypt("plain-old-password") == "plain-old-password"


def test_every_connect_call_decrypts_the_password():
    """No route connects with the stored (encrypted) value directly."""
    import re
    for path in ("app/routes/database_routes.py", "app/routes/warehouse_routes.py"):
        src = open(path, encoding="utf-8").read()
        raw = re.findall(r"password=(?:target_)?connection\.password\b", src)
        assert not raw, f"{path} passes the stored password without decrypt(): {raw}"
