"""
Companies (F01), sign-up and verification (F02), sign-in and tokens (F03)
and approving colleagues (F04), through the real API.
"""
from datetime import datetime, timedelta

from flask_jwt_extended import create_access_token

from app import db, limiter
from app.models.audit_log import AuditLog
from app.models.company import Company
from app.models.user import User
from app.utils import server_session
from tests.world import app, auth, client, people  # noqa: F401


def _company(code="NEWCO", admin_email="founder@newco.test"):
    return {"company_code": code, "company_name": "New Co", "initial_admin_email": admin_email}


def _register(client, email, password="Passw0rd!", **extra):
    body = {"name": "New Person", "email": email, "password": password,
            "confirm_password": password, "agree_terms": True, **extra}
    return client.post("/api/auth/register", json=body)


# ---------------------------------------------------------------- F01
def test_super_admin_creates_a_company(client, people, auth):
    r = client.post("/api/platform/companies", json=_company(), headers=auth(people["sa"]))
    assert r.status_code == 201, r.json
    company = db.session.get(Company, "NEWCO")
    assert company.company_name == "New Co"
    assert company.initial_admin_email == "founder@newco.test"
    listed = client.get("/api/platform/companies", headers=auth(people["sa"])).json["companies"]
    assert "NEWCO" in [c["company_code"] for c in listed]


def test_non_super_admin_cannot_create_a_company(client, people, auth):
    for who in ("admin", "asha", "zed"):
        r = client.post("/api/platform/companies", json=_company(), headers=auth(people[who]))
        assert r.status_code == 403, who
    assert db.session.get(Company, "NEWCO") is None


def test_duplicate_company_code_is_refused(client, people, auth):
    r = client.post("/api/platform/companies", json=_company("ACME"), headers=auth(people["sa"]))
    assert r.status_code == 400
    assert "already exists" in r.json["message"]
    assert Company.query.filter_by(company_code="ACME").count() == 1


def test_first_admin_email_becomes_admin_at_sign_up(client, people, auth):
    client.post("/api/platform/companies", json=_company(), headers=auth(people["sa"]))
    assert _register(client, "founder@newco.test", company_code="NEWCO").status_code == 201
    founder = User.query.filter_by(email="founder@newco.test").one()
    assert (founder.company_code, founder.role, founder.status) == ("NEWCO", "admin", "active")
    # Anyone else signing up under NEWCO waits for that admin.
    assert _register(client, "staff@newco.test", company_code="NEWCO").status_code == 201
    staff = User.query.filter_by(email="staff@newco.test").one()
    assert (staff.role, staff.status) == ("user", "pending")


# ---------------------------------------------------------------- F02
def test_expired_verification_link_is_refused(client, app):
    _register(client, "late@x.test")
    user = User.query.filter_by(email="late@x.test").one()
    user.verification_token_expires = datetime.utcnow() - timedelta(minutes=1)
    db.session.commit()
    r = client.get(f"/api/auth/verify-email?token={user.verification_token}")
    assert r.status_code == 400 and "expired" in r.json["message"]
    assert db.session.get(User, user.id).email_verified is False


def test_resend_verification_sends_a_new_working_link(client, app):
    _register(client, "again@x.test")
    first = app.sent_links[-1][1]
    r = client.post("/api/auth/resend-verification", json={"email": "again@x.test"})
    assert r.status_code == 200
    second = app.sent_links[-1][1]
    assert len(app.sent_links) == 2 and first != second
    # The old link no longer works; the new one does.
    assert client.get("/api/auth/verify-email?token=" + first.split("token=")[1]).status_code == 400
    assert client.get("/api/auth/verify-email?token=" + second.split("token=")[1]).status_code == 200
    assert User.query.filter_by(email="again@x.test").one().email_verified is True


def test_resend_for_unknown_email_does_not_reveal_it(client, app):
    r = client.post("/api/auth/resend-verification", json={"email": "nobody@x.test"})
    assert r.status_code == 200 and app.sent_links == []


def test_weak_password_is_accepted_today(client):
    """Expected (Test Cases): refused with password rules. Saarthi has no
    password rule yet, so a one-character password is accepted. This test
    records today's behaviour; it fails once a rule is added, as a reminder
    to update the case."""
    r = _register(client, "weak@x.test", password="a")
    assert r.status_code == 201


# ---------------------------------------------------------------- F03
def test_token_stops_working_after_restart_or_expiry(client, people, auth, monkeypatch):
    headers = auth(people["asha"])
    assert client.get("/api/auth/profile", headers=headers).status_code == 200
    # A server restart changes the server-run id stamped in every token.
    monkeypatch.setattr(server_session, "current_server_epoch", lambda: "a-new-server-run")
    r = client.get("/api/auth/profile", headers=headers)
    assert r.status_code == 401 and r.json["reason"] == "session_expired"
    monkeypatch.undo()
    # An expired token is refused too.
    old = create_access_token(identity=str(people["asha"].id), expires_delta=timedelta(seconds=-1))
    assert client.get("/api/auth/profile", headers={"Authorization": f"Bearer {old}"}).status_code == 401


def test_login_rate_limit_returns_429_on_the_11th_try(client, people, monkeypatch):
    # In-memory counts for this app, whatever an earlier test set the limiter to.
    monkeypatch.setitem(client.application.config, "RATELIMIT_ENABLED", True)
    monkeypatch.setitem(client.application.config, "RATELIMIT_STORAGE_URI", "memory://")
    limiter.init_app(client.application)
    monkeypatch.setattr(limiter, "enabled", True)
    limiter.reset()
    codes = [client.post("/api/auth/login", json={"email": "asha@acme.test", "password": "wrong"}).status_code
             for _ in range(11)]
    assert codes[:10] == [401] * 10
    assert codes[10] == 429


# ---------------------------------------------------------------- F04
def test_admin_rejects_a_colleague(client, people, auth):
    r = client.post(f"/api/auth/reject/{people['pending'].id}", headers=auth(people["admin"]))
    assert r.status_code == 200
    assert db.session.get(User, people["pending"].id).status == "rejected"
    login = client.post("/api/auth/login", json={"email": "pending@acme.test", "password": "Passw0rd!"})
    assert login.status_code == 403


def test_non_admin_cannot_approve_or_reject(client, people, auth):
    pid = people["pending"].id
    assert client.post(f"/api/auth/approve/{pid}", headers=auth(people["asha"])).status_code == 403
    assert client.post(f"/api/auth/reject/{pid}", headers=auth(people["asha"])).status_code == 403
    # Another company's admin cannot either.
    assert client.post(f"/api/auth/approve/{pid}", headers=auth(people["zed"])).status_code == 404
    assert db.session.get(User, pid).status == "pending"


def test_approve_and_reject_each_write_one_audit_row(client, people, auth):
    extra = User(name="Two", email="two@acme.test", company_code="ACME", role="user", status="pending")
    extra.set_password("x")
    db.session.add(extra)
    db.session.commit()
    client.post(f"/api/auth/approve/{people['pending'].id}", headers=auth(people["admin"]))
    client.post(f"/api/auth/reject/{extra.id}", headers=auth(people["admin"]))
    rows = AuditLog.query.filter(AuditLog.action.in_(["employee_approved", "employee_rejected"])).all()
    got = sorted((r.action, r.user_id, r.resource_id) for r in rows)
    assert got == sorted([("employee_approved", people["admin"].id, people["pending"].id),
                          ("employee_rejected", people["admin"].id, extra.id)])
