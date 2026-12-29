"""
Tests that call a REAL AI model.

The model comes from the project's .env (or the environment):

    OPENAI_API_KEY=...                       # enough on its own: gpt-4o-mini is used
    SAARTHI_TEST_MODEL=gpt-4o-mini           # optional; as Saarthi's model menu names it:
                                             # gpt-..., claude-..., gemini-..., deepseek-...,
                                             # or ollama://llama3 for a local model
    OPENAI_API_KEY=... / ANTHROPIC_API_KEY=... / GOOGLE_API_KEY=... / DEEPSEEK_API_KEY=...
    OLLAMA_BASE_URL=http://localhost:11434   # only for ollama:// models

With no model or no key for it, every test here is SKIPPED with a reason
starting "CANNOT TEST", which the test-cycle runner records as C. With a
key, these few tests make real (small, paid) calls to that model.

AI answers vary, so each test checks only what any correct answer must do
(the right data source, a key word), never exact wording.
"""
import os
import socket
from pathlib import Path
from urllib.parse import urlparse

import pytest

ROOT = Path(__file__).resolve().parents[2]

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=False)
except ImportError:  # python-dotenv is in requirements.txt; never fatal here
    pass

PROVIDER_KEYS = (("claude", "ANTHROPIC_API_KEY"), ("gemini", "GOOGLE_API_KEY"),
                 ("deepseek", "DEEPSEEK_API_KEY"))


def test_model() -> str:
    """SAARTHI_TEST_MODEL, or gpt-4o-mini when only a real OPENAI_API_KEY is set."""
    chosen = (os.getenv("SAARTHI_TEST_MODEL") or "").strip()
    if chosen:
        return chosen
    key = (os.getenv("OPENAI_API_KEY") or "").strip()
    return "gpt-4o-mini" if key.startswith("sk-") and key != "sk-test" else ""


test_model.__test__ = False  # a helper, not a test


def _reachable(url: str) -> bool:
    parsed = urlparse(url if "://" in url else f"http://{url}")
    try:
        with socket.create_connection((parsed.hostname, parsed.port or 80), timeout=3):
            return True
    except OSError:
        return False


def why_not_runnable(model: str) -> str | None:
    """None when `model` can be called, else the reason it cannot."""
    if not model:
        return "CANNOT TEST: no AI model configured - set OPENAI_API_KEY (or SAARTHI_TEST_MODEL and its key) in .env"
    bare = model.split("://", 1)[-1].lower()
    if model.startswith("ollama://") or bare.startswith("llama"):
        url = os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"
        return None if _reachable(url) else f"CANNOT TEST: Ollama is not reachable at {url} (set OLLAMA_BASE_URL)"
    for word, key in PROVIDER_KEYS:
        if word in bare:
            return None if os.getenv(key) else f"CANNOT TEST: {model} needs {key} in .env"
    return None if os.getenv("OPENAI_API_KEY") else f"CANNOT TEST: {model} needs OPENAI_API_KEY in .env"


def pytest_collection_modifyitems(config, items):
    reason = why_not_runnable(test_model())
    for item in items:
        if "tests/llm/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.llm)
            if reason:
                item.add_marker(pytest.mark.skip(reason=reason))


def pytest_configure(config):
    config.addinivalue_line("markers", "llm: calls a real AI model (configured in .env)")


@pytest.fixture
def model_name():
    return test_model()


@pytest.fixture
def app():
    from app import create_app, db, limiter
    app = create_app("testing")
    limiter.enabled = False
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def user(app):
    from app import db
    from app.models import User
    u = User(name="Eval", email="eval@acme.test", company_code=None, role="admin",
             status="active", email_verified=True)
    u.set_password("password123")
    db.session.add(u)
    db.session.commit()
    model = test_model()
    if model.startswith("ollama://"):
        # Saarthi reads a local model's address from its saved configuration.
        from app.models.model_config import ModelConfiguration
        db.session.add(ModelConfiguration(
            name="test model", model=model, provider="Ollama", user_id=u.id,
            settings={"base_url": os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434"}))
        db.session.commit()
    return u
