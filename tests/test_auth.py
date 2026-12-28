"""
Sign-up, email verification, sign-in, profile and sign-out (/api/auth).
"""
import pytest

from app import create_app, db, limiter
from app.models import User
from app.routes import auth_routes

EMAIL, PASSWORD, NAME = "test@example.com", "password123", "Test User"


@pytest.fixture
def app(monkeypatch):
    app = create_app('testing')
    limiter.enabled = False
    # No real email in tests: remember the verification links instead.
    app.sent_links = []
    monkeypatch.setattr(auth_routes, "send_verification_email",
                        lambda to, name, link: app.sent_links.append((to, link)))
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


def register(client, email=EMAIL, password=PASSWORD, **extra):
    body = {"name": NAME, "email": email, "password": password,
            "confirm_password": password, "agree_terms": True, **extra}
    return client.post('/api/auth/register', json=body)


def login(client, email=EMAIL, password=PASSWORD):
    return client.post('/api/auth/login', json={"email": email, "password": password})


def verify(client, app, email=EMAIL):
    link = [l for to, l in app.sent_links if to == email][-1]
    token = link.split("token=", 1)[1]
    return client.get(f'/api/auth/verify-email?token={token}')


@pytest.fixture
def auth_headers(client, app):
    """A signed-up, verified and signed-in user."""
    assert register(client).status_code == 201
    assert verify(client, app).status_code == 200
    response = login(client)
    assert response.status_code == 200, response.json
    return {'Authorization': f"Bearer {response.json['access_token']}"}


def test_register_user(client, app):
    response = register(client)
    assert response.status_code == 201
    user = User.query.filter_by(email=EMAIL).one()
    # No company code: an individual account that is its own admin, active,
    # but not verified until the emailed link is opened.
    assert (user.role, user.status, user.email_verified) == ("admin", "active", False)
    assert user.check_password(PASSWORD) and user.password_hash != PASSWORD
    assert [to for to, _ in app.sent_links] == [EMAIL]


@pytest.mark.parametrize("change, message", [
    ({"confirm_password": "different"}, "do not match"),
    ({"agree_terms": False}, "Terms"),
    ({"name": ""}, "Missing"),
    ({"company_code": "NO-SUCH-CO"}, "Unknown company code"),
])
def test_register_rejects_bad_forms(client, change, message):
    body = {"name": NAME, "email": EMAIL, "password": PASSWORD,
            "confirm_password": PASSWORD, "agree_terms": True, **change}
    response = client.post('/api/auth/register', json=body)
    assert response.status_code == 400
    assert message in response.json["message"]
    assert User.query.count() == 0


def test_register_rejects_a_second_account_for_the_same_email(client):
    assert register(client).status_code == 201
    response = register(client, email=EMAIL.upper())  # email is case-insensitive
    assert response.status_code == 400
    assert "already exists" in response.json["message"]


def test_login_user(client, app):
    register(client)
    blocked = login(client)
    assert blocked.status_code == 403 and blocked.json["reason"] == "email_not_verified"

    assert verify(client, app).status_code == 200
    response = login(client, email="  TEST@example.com ")
    assert response.status_code == 200
    assert response.json["access_token"]
    assert response.json["user"]["email"] == EMAIL
    assert User.query.filter_by(email=EMAIL).one().last_login is not None


def test_login_rejects_wrong_password_and_unknown_user(client, app):
    register(client)
    verify(client, app)
    for email, password in ((EMAIL, "wrong-password"), ("nobody@example.com", PASSWORD)):
        response = login(client, email, password)
        assert response.status_code == 401
        assert "access_token" not in response.json
    assert login(client, EMAIL, "").status_code == 400


def test_verification_link_works_once_only(client, app):
    register(client)
    assert verify(client, app).status_code == 200
    again = verify(client, app)
    assert again.status_code == 400  # the token is cleared once used
    assert client.get('/api/auth/verify-email?token=made-up').status_code == 400


def test_get_profile(client, auth_headers):
    response = client.get('/api/auth/profile', headers=auth_headers)
    assert response.status_code == 200
    profile = response.json["user"]
    assert (profile["email"], profile["name"]) == (EMAIL, NAME)
    assert profile["is_superadmin"] is False
    assert "password_hash" not in profile


def test_profile_needs_a_valid_token(client):
    assert client.get('/api/auth/profile').status_code == 401
    bad = client.get('/api/auth/profile', headers={'Authorization': 'Bearer not-a-token'})
    assert bad.status_code in (401, 422)


def test_logout_user(client, auth_headers):
    response = client.post('/api/auth/logout', headers=auth_headers)
    assert response.status_code == 200
    assert client.post('/api/auth/logout').status_code == 401
