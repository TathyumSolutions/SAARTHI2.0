"""
A model's saved API key never leaves the server.

- Model configuration API responses leave the key out and say only whether
  one is saved (has_custom_key).
- Editing a configuration without typing a key keeps the saved key.
- When a question is asked, the server finds the key itself
  (chat_routes.resolve_model_credentials): from the user's own
  configuration, or their real company's - never from another company's
  row, and never across individual accounts (which all share the stand-in
  company code 'default_company').
"""
import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models import User
from app.models.model_config import ModelConfiguration
from app.routes.chat_routes import resolve_model_credentials

SECRET = "sk-test-0123456789abcdef"
MODEL = "gpt-4o-mini"


@pytest.fixture
def app():
    app = create_app('testing')
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


def make_user(email, company_code=None):
    user = User(name=email.split("@")[0], email=email, company_code=company_code,
                role="admin", status="active", email_verified=True)
    user.set_password("password123")
    db.session.add(user)
    db.session.commit()
    return user


def headers(user):
    return {"Authorization": f"Bearer {create_access_token(identity=str(user.id))}"}


def save_config(user, key=SECRET, model=MODEL, company_code=None):
    cfg = ModelConfiguration(name=f"{user.email} {model}", model=model, provider="OpenAI",
                             settings={"custom_key": key, "company_code": company_code or "default_company"},
                             company_code=company_code, user_id=user.id)
    db.session.add(cfg)
    db.session.commit()
    return cfg


def test_configuration_responses_never_contain_the_key(app):
    alice = make_user("alice@example.com")
    client = app.test_client()
    created = client.post('/api/model-config/configurations', headers=headers(alice), json={
        "name": "My GPT", "model": MODEL, "provider": "OpenAI", "settings": {"custom_key": SECRET}})
    assert created.status_code == 201, created.json
    cfg_id = created.json["configuration"]["id"]

    responses = [
        created,
        client.get('/api/model-config/configurations', headers=headers(alice)),
        client.get(f'/api/model-config/configurations/{cfg_id}', headers=headers(alice)),
    ]
    for response in responses:
        assert response.status_code in (200, 201)
        assert SECRET not in response.get_data(as_text=True)
    settings = created.json["configuration"]["settings"]
    assert "custom_key" not in settings and settings["has_custom_key"] is True

    # ...but it is still saved, for the server to use.
    assert db.session.get(ModelConfiguration, cfg_id).settings["custom_key"] == SECRET


def test_editing_without_a_key_keeps_the_saved_key(app):
    alice = make_user("alice@example.com")
    cfg = save_config(alice)
    response = app.test_client().put(f'/api/model-config/configurations/{cfg.id}', headers=headers(alice),
                                     json={"name": "Renamed", "settings": {"temperature": 0.2}})
    assert response.status_code == 200, response.json
    assert SECRET not in response.get_data(as_text=True)
    saved = db.session.get(ModelConfiguration, cfg.id)
    assert saved.name == "Renamed" and saved.settings["custom_key"] == SECRET


def test_chat_page_does_not_keep_or_send_keys():
    page = open("app/templates/index.html", encoding="utf-8").read()
    assert "body.custom_key" not in page
    assert "custom_key: settings.custom_key" not in page


def test_server_uses_the_users_own_key(app):
    alice = make_user("alice@example.com")
    save_config(alice)
    key, _ = resolve_model_credentials(MODEL, "default_company", user_id=alice.id)
    assert key == SECRET


def test_individual_accounts_never_get_each_others_keys(app):
    alice, bob = make_user("alice@example.com"), make_user("bob@example.com")
    save_config(alice)
    key, _ = resolve_model_credentials(MODEL, "default_company", user_id=bob.id)
    assert key == ""


def test_company_key_is_used_only_by_people_it_is_granted_to(app):
    """Same company is not enough: an admin grants the model in Resource
    Mapping first. Another company never gets it."""
    from app.models.resource_mapping import ResourceMapping
    admin = make_user("admin@acme.test", company_code="ACME")
    colleague = make_user("dev@acme.test", company_code="ACME")
    outsider = make_user("x@other.test", company_code="OTHER")
    cfg = save_config(admin, company_code="ACME")
    assert resolve_model_credentials(MODEL, "ACME", user_id=colleague.id)[0] == ""
    db.session.add(ResourceMapping(user_id=colleague.id, resource_type="llm", resource_id=cfg.id, granted_by_user_id=admin.id,
                                   company_code="ACME"))
    db.session.commit()
    assert resolve_model_credentials(MODEL, "ACME", user_id=colleague.id)[0] == SECRET
    assert resolve_model_credentials(MODEL, "OTHER", user_id=outsider.id)[0] == ""


def test_a_key_sent_with_the_request_is_kept(app):
    alice = make_user("alice@example.com")
    save_config(alice)
    key, _ = resolve_model_credentials(MODEL, "default_company", custom_key="sk-from-request", user_id=alice.id)
    assert key == "sk-from-request"
