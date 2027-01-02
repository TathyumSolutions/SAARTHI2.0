"""
Local (Ollama) model failures fall back to a cloud model - see
app/services/ollama_fallback.py. Runs against in-memory SQLite; the cloud
LLM and Ollama HTTP calls are replaced with fakes.
"""
import os
import sys
from concurrent.futures import ThreadPoolExecutor
import contextvars

import pytest
import requests
from flask import Flask

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import db  # noqa: E402
from app.models.model_config import ModelConfiguration  # noqa: E402
from app.services import model_routing_service as routing, ollama_fallback  # noqa: E402
from app.services.stream_manager import stream_manager  # noqa: E402

USER_ID = 7
SESSION = "sess-fallback"


class _FakeResponse:
    def __init__(self, content):
        self.content = content
        self.usage_metadata = {}


class _FakeLLM:
    def __init__(self, model):
        self.model = model
        self.prompts = []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        return _FakeResponse(f"answer from {self.model}")


@pytest.fixture
def app_ctx(monkeypatch):
    flask_app = Flask(__name__)
    flask_app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite://",
        SQLALCHEMY_BINDS={"core": "sqlite://", "resources": "sqlite://", "workspace": "sqlite://"},
    )
    db.init_app(flask_app)
    built = []

    def fake_resolve(model, key, **kwargs):
        llm = _FakeLLM(model)
        llm.key = key
        built.append(llm)
        return llm

    import app.services.llm_providers as providers
    monkeypatch.setattr(providers, "resolve_dynamic_llm", fake_resolve)
    with flask_app.app_context():
        db.create_all()
        # Only approved models may take over (see Governance > Model Routing).
        for model in ("api://gpt-4o", "api://claude-3-5-sonnet"):
            routing.approve_model(f"user:{USER_ID}", model)
        stream_manager.start_new_query(SESSION)
        yield built
        db.session.remove()
        db.drop_all()


def _steps():
    return [p["step"] for p in stream_manager.session_history.get(SESSION, [])]


def _failing_ollama():
    raise requests.HTTPError("500 Server Error: Internal Server Error for url: http://ollama:11434/api/generate")


def test_successful_local_call_is_used_as_is(app_ctx):
    with ollama_fallback.request_context("api://gpt-4o", "sk-chat", user_id=USER_ID, session_id=SESSION):
        text = ollama_fallback.run_with_fallback(lambda: "local answer", "prompt",
                                                 purpose="t", local_model="llama2:7b")
    assert text == "local answer"
    assert app_ctx == []  # no cloud model built
    assert not any("Model Fallback" in str(s) for s in _steps())


def test_failure_falls_back_to_the_chat_bar_cloud_model(app_ctx):
    with ollama_fallback.request_context("api://gpt-4o", "sk-chat", user_id=USER_ID, session_id=SESSION):
        text = ollama_fallback.run_with_fallback(_failing_ollama, "the prompt",
                                                 purpose="query_sense.plan", local_model="ollama://llama2:7b")
    assert text == "answer from gpt-4o"
    assert app_ctx[0].key == "sk-chat"
    assert app_ctx[0].prompts == ["the prompt"]
    note = next(s for s in _steps() if isinstance(s, str) and s.startswith("Model Fallback - "))
    assert note == "Model Fallback - Llama 2 7B was unavailable, so this step used GPT-4o instead."


def test_empty_local_reply_also_falls_back(app_ctx):
    with ollama_fallback.request_context("api://gpt-4o", "sk-chat", user_id=USER_ID, session_id=SESSION):
        text = ollama_fallback.run_with_fallback(lambda: "   ", "p", purpose="t", local_model="llama2:7b")
    assert text == "answer from gpt-4o"


def test_chat_bar_on_llama_falls_back_to_first_configured_cloud_model(app_ctx):
    db.session.add(ModelConfiguration(name="Claude", model="api://claude-3-5-sonnet", provider="Anthropic",
                                      settings={"custom_key": "sk-claude"}, user_id=USER_ID))
    db.session.commit()
    with ollama_fallback.request_context("ollama://llama2:7b", "", user_id=USER_ID, session_id=SESSION):
        text = ollama_fallback.run_with_fallback(_failing_ollama, "p", purpose="t", local_model="llama2:7b")
    assert text == "answer from claude-3-5-sonnet"


def test_no_cloud_model_keeps_the_original_error(app_ctx):
    with ollama_fallback.request_context("ollama://llama2:7b", "", user_id=USER_ID, session_id=SESSION):
        with pytest.raises(requests.HTTPError):
            ollama_fallback.run_with_fallback(_failing_ollama, "p", purpose="t", local_model="llama2:7b")
    assert app_ctx == []


def test_outside_a_request_the_error_is_kept(app_ctx):
    with pytest.raises(requests.HTTPError):
        ollama_fallback.run_with_fallback(_failing_ollama, "p", purpose="t", local_model="llama2:7b")


def test_context_reaches_worker_threads(app_ctx):
    with ollama_fallback.request_context("api://gpt-4o", "sk-chat", user_id=USER_ID, session_id=SESSION):
        with ThreadPoolExecutor(max_workers=1) as pool:
            target = pool.submit(contextvars.copy_context().run, ollama_fallback.resolve_fallback_model).result()
    assert target == ("api://gpt-4o", "sk-chat")


def test_ollama_generate_falls_back_when_ollama_returns_500(app_ctx, monkeypatch):
    from app.services.databridge_services import ollama_client

    class _Resp:
        status_code = 500

        def raise_for_status(self):
            raise requests.HTTPError("500 Server Error")

    monkeypatch.setattr(requests, "post", lambda *a, **k: _Resp())
    with ollama_fallback.request_context("api://gpt-4o", "sk-chat", user_id=USER_ID, session_id=SESSION):
        text, resp_json = ollama_client.ollama_generate(
            "http://ollama:11434/api/generate", "llama2:7b", "plan this", purpose="query_sense.plan")
    assert text == "answer from gpt-4o"
    assert resp_json == {}
