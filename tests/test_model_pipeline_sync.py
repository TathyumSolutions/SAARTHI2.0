"""
Chat bar <-> Settings > Model Selection sync.

The chat bar saves its model as the pipeline's main model
(PUT /api/user/model-pipeline/main-model) and reads it back on load, so the
two always show the same model. Runs against in-memory SQLite with only the
model-pipeline blueprint.
"""
import os
import sys

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import db  # noqa: E402
from app.models.model_config import ModelConfiguration  # noqa: E402
from app.models.user_model_pipeline import UserModelPipeline  # noqa: E402

USER_ID = 5


@pytest.fixture
def client():
    from app.routes import user_model_pipeline_routes

    flask_app = Flask(__name__)
    flask_app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite://",
        SQLALCHEMY_BINDS={"core": "sqlite://", "resources": "sqlite://", "workspace": "sqlite://"},
        JWT_SECRET_KEY="test-secret-key-that-is-long-enough-for-hs256",
    )
    db.init_app(flask_app)
    JWTManager(flask_app)
    flask_app.register_blueprint(user_model_pipeline_routes.bp)
    with flask_app.app_context():
        db.create_all()
        db.session.add(ModelConfiguration(name="GPT-4o", model="api://gpt-4o", provider="OpenAI",
                                          settings={}, user_id=USER_ID))
        db.session.commit()
        token = create_access_token(identity=str(USER_ID))
        test_client = flask_app.test_client()
        test_client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"
        yield test_client
        db.session.remove()
        db.drop_all()


def _pipeline():
    return UserModelPipeline.query.filter_by(user_id=USER_ID).first()


def test_chat_bar_change_creates_the_setting(client):
    res = client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://gpt-4o"})
    assert res.status_code == 200, res.json
    assert _pipeline().main_model == "api://gpt-4o"
    assert client.get("/api/user/model-pipeline").json["config"]["main_model"] == "api://gpt-4o"


def test_overrides_that_repeated_the_old_main_model_follow_the_new_one(client):
    db.session.add(ModelConfiguration(name="GPT-4o mini", model="api://gpt-4o-mini", provider="OpenAI",
                                      settings={}, user_id=USER_ID))
    db.session.add(UserModelPipeline(
        user_id=USER_ID, main_model="api://gpt-4o",
        step_models={"Query Sense": "api://gpt-4o", "SQL Generator": "api://gpt-4o-mini"},
    ))
    db.session.commit()

    db.session.add(ModelConfiguration(name="GPT-4.1", model="api://gpt-4.1", provider="OpenAI",
                                      settings={}, user_id=USER_ID))
    db.session.commit()
    client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://gpt-4.1"})

    # "Query Sense: gpt-4o" only mirrored the old main model -> dropped; the
    # deliberate same-kind "SQL Generator" choice is kept.
    assert _pipeline().step_models == {"SQL Generator": "api://gpt-4o-mini"}


def test_choosing_gpt_moves_llama_steps_onto_gpt(client):
    # Steps left on Llama (e.g. by the former Balanced (Hybrid) preset);
    # choosing GPT in the chat bar must put them all on GPT.
    db.session.add(UserModelPipeline(
        user_id=USER_ID, main_model="ollama://llama2:7b", model_type_preference="hybrid",
        step_models={"Query Sense": "ollama://llama2:7b", "Query Formatter": "llama2:7b",
                     "SQL Generator": "api://gpt-4o"},
    ))
    db.session.commit()

    res = client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://gpt-4o"})
    assert res.status_code == 200, res.json

    pipeline = _pipeline()
    assert pipeline.main_model == "api://gpt-4o"
    assert pipeline.step_models == {}  # every step follows GPT-4o
    assert pipeline.model_type_preference == "api"


def test_choosing_llama_moves_gpt_steps_onto_llama(client):
    db.session.add(UserModelPipeline(
        user_id=USER_ID, main_model="api://gpt-4o",
        step_models={"SQL Generator": "api://gpt-4o-mini", "Error Diagnosis": "gpt-4o"},
    ))
    db.session.commit()

    client.put("/api/user/model-pipeline/main-model", json={"main_model": "ollama://llama2:7b"})

    pipeline = _pipeline()
    assert pipeline.step_models == {}
    assert pipeline.model_type_preference == "oss"


def test_unknown_model_is_rejected(client):
    res = client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://made-up"})
    assert res.status_code == 400


def test_settings_page_accepts_configured_model_ids(client):
    res = client.post("/api/user/model-pipeline", json={
        "main_model": "api://gpt-4o", "model_type_preference": "api",
        "step_models": {"SQL Generator": "api://gpt-4o-mini"},
    })
    assert res.status_code == 200, res.json
    assert _pipeline().step_models == {"SQL Generator": "api://gpt-4o-mini"}


def test_saving_never_keeps_a_step_of_the_other_kind(client):
    # The main model decides the kind: Llama steps under GPT are not saved.
    res = client.post("/api/user/model-pipeline", json={
        "main_model": "api://gpt-4o", "model_type_preference": "oss",
        "step_models": {"Query Sense": "ollama://llama2:7b", "Query Validator": "llama2:7b",
                        "SQL Generator": "api://gpt-4o-mini"},
    })
    assert res.status_code == 200, res.json
    pipeline = _pipeline()
    assert pipeline.step_models == {"SQL Generator": "api://gpt-4o-mini"}
    assert pipeline.model_type_preference == "api"


def test_stale_hybrid_settings_are_cleaned_when_read(client):
    # Saved under the former Balanced (Hybrid) preset with GPT already the
    # main model - re-selecting GPT in the chat bar never touched it, so
    # Query Sense kept running (and showing) Llama.
    db.session.add(UserModelPipeline(
        user_id=USER_ID, main_model="api://gpt-4o", model_type_preference="hybrid",
        step_models={"Query Sense": "llama2:7b", "Query Validator": "ollama://llama2:7b",
                     "SQL Generator": "api://gpt-4o-mini"},
    ))
    db.session.commit()

    config = client.get("/api/user/model-pipeline").json["config"]
    assert config["step_models"] == {"SQL Generator": "api://gpt-4o-mini"}
    assert config["model_type_preference"] == "api"
    db.session.expire_all()
    assert _pipeline().step_models == {"SQL Generator": "api://gpt-4o-mini"}  # persisted


def test_hybrid_preset_no_longer_exists(client):
    res = client.get("/api/models/recommendations?type=hybrid")
    assert res.json["preset_type"] == "api"
    assert all("llama" not in m for m in res.json["recommendations"].values())
    res = client.post("/api/user/model-pipeline/auto-fill", json={"action": "use_preset", "preset_type": "hybrid"})
    assert res.status_code == 400


def test_requires_login(client):
    client.environ_base.pop("HTTP_AUTHORIZATION")
    res = client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://gpt-4o"})
    assert res.status_code == 401


def test_main_model_from_settings_is_the_default_for_requests_without_one(client):
    from app.services.model_selection_service import get_user_main_model

    assert get_user_main_model(USER_ID) is None  # nothing selected yet
    client.put("/api/user/model-pipeline/main-model", json={"main_model": "api://gpt-4o"})
    assert get_user_main_model(USER_ID) == "api://gpt-4o"
    # A bare registry name is returned in the routable form.
    _pipeline().main_model = "gpt-4o"
    db.session.commit()
    assert get_user_main_model(USER_ID) == "api://gpt-4o"
