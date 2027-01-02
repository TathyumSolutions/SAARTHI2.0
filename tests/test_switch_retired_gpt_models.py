"""scripts/switch_retired_gpt_models.py against in-memory SQLite."""
import importlib.util
from pathlib import Path

import pytest
from flask import Flask

from app import db
from app.models.model_config import ModelConfiguration
from app.models.user import User
from app.models.user_model_pipeline import UserModelPipeline

_spec = importlib.util.spec_from_file_location(
    "switch_retired_gpt_models",
    Path(__file__).resolve().parent.parent / "scripts" / "switch_retired_gpt_models.py")
script = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(script)


@pytest.fixture(autouse=True)
def database(monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "new-main")
    monkeypatch.setenv("OPENAI_MINI_MODEL", "new-mini")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite://",
                      SQLALCHEMY_BINDS={k: "sqlite://" for k in ("core", "resources", "workspace")})
    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield
        db.session.remove()


def _config(model, name="My model", user_id=1, **settings):
    row = ModelConfiguration(name=name, model=model, provider="OpenAI", user_id=user_id, settings=settings)
    db.session.add(row)
    db.session.commit()
    return row


def _pipeline(user_id=1, main="api://gpt-4o", steps=None):
    row = UserModelPipeline(user_id=user_id, main_model=main, step_models=steps or {})
    db.session.add(row)
    db.session.commit()
    return row


@pytest.mark.parametrize("old, new", [
    ("api://gpt-4o", "api://new-main"), ("gpt-4o-mini", "new-mini"),
    ("api://gpt-4o-2024-08-06", "api://new-main"), ("gpt-4.1-mini", "new-mini"),
    ("gpt-4o-audio-preview", None), ("api://claude-3-5-sonnet", None), ("ollama://llama2:7b", None), (None, None),
])
def test_replacement(old, new):
    assert script.replacement_for(old) == new


def test_preview_saves_nothing():
    row = _config("api://gpt-4o")
    assert script.switch() == (1, 0)
    db.session.expire_all()
    assert row.model == "api://gpt-4o"


def test_apply_updates_selections_and_keeps_keys():
    row = _config("api://gpt-4o-mini", name="GPT-4o Mini", custom_key="sk-1",
                  step_overrides={"sql_generator": "api://gpt-4o", "query_sense": "llama2:7b"})
    other = _config("api://claude-3-5-sonnet")
    pipeline = _pipeline(steps={"SQL Generator": "gpt-4o", "Query Sense": "llama2:7b"})
    assert script.switch(apply=True) == (2, 0)
    db.session.expire_all()
    assert (row.model, row.name) == ("api://new-mini", "new-mini")
    assert row.settings == {"custom_key": "sk-1", "step_overrides": {
        "sql_generator": "api://new-main", "query_sense": "llama2:7b"}}
    assert other.model == "api://claude-3-5-sonnet"
    assert pipeline.main_model == "api://new-main"
    assert pipeline.step_models == {"SQL Generator": "new-main", "Query Sense": "llama2:7b"}
    assert script.switch(apply=True) == (0, 0)


def test_custom_endpoints_and_their_users_are_left_for_review():
    row = _config("api://gpt-4o", user_id=1, base_url="https://acme.openai.azure.com")
    mine, unrelated = _pipeline(1), _pipeline(2)
    assert script.switch(apply=True) == (1, 2)
    db.session.expire_all()
    assert row.model == mine.main_model == "api://gpt-4o"
    assert unrelated.main_model == "api://new-main"


def test_refuses_when_env_still_names_a_retired_model(monkeypatch):
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o")
    with pytest.raises(SystemExit, match="retired"):
        script.switch(apply=True)


def test_model_routing_moves_with_the_models():
    from app.models.model_routing import ApprovedModel, ModelRoutingSettings
    from app.services import model_routing_service as routing
    org = "company:ACME"
    for model in ("api://gpt-4o", "api://gpt-4.1", "api://gpt-4o-mini", "api://claude-x"):
        routing.approve_model(org, model)
    row = ModelRoutingSettings.query.one()
    row.primary_model, row.backup_model = "api://gpt-4o", "api://claude-x"
    row.step_overrides = {"sql_generator": {"primary_model": "api://gpt-4o-mini", "method": "fixed"}}
    db.session.commit()
    script.switch(apply=True)
    assert {m.model for m in ApprovedModel.query.filter_by(org_key=org)} >= {"api://new-main", "api://new-mini", "api://claude-x"}
    assert not [m for m in ApprovedModel.query.filter_by(org_key=org) if script.replacement_for(m.model)]
    assert (row.primary_model, row.backup_model) == ("api://new-main", "api://claude-x")
    assert row.step_overrides == {"sql_generator": {"primary_model": "api://new-mini", "method": "fixed"}}
    assert script.switch(apply=True) == (0, 0)
