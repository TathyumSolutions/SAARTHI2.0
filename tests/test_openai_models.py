"""GPT model names come from .env only (app/services/openai_models.py)."""
import ast
import importlib
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from app.services import model_registry_service, model_selection_service, openai_models, router_llm

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def models_env(monkeypatch):
    def set_env(main="", mini="", effort=""):
        monkeypatch.setenv("OPENAI_MODEL", main)
        monkeypatch.setenv("OPENAI_MINI_MODEL", mini)
        monkeypatch.setenv("OPENAI_REASONING_EFFORT", effort)
    return set_env


def _client_kwargs(model, temperature=0):
    with patch("langchain_openai.ChatOpenAI") as chat:
        openai_models.openai_chat_model(model, temperature=temperature, api_key="sk-x")
    return chat.call_args.kwargs


def test_models_are_read_from_the_environment(models_env):
    models_env("new-main", "new-mini")
    assert (openai_models.openai_model(), openai_models.openai_mini_model()) == ("new-main", "new-mini")


@pytest.mark.parametrize("main, mini", [("only", ""), ("", "only")])
def test_one_model_is_used_for_both(models_env, main, mini):
    models_env(main, mini)
    assert openai_models.openai_model() == openai_models.openai_mini_model() == "only"


def test_missing_configuration_says_what_to_set(models_env):
    models_env()
    with pytest.raises(openai_models.OpenAIModelNotConfigured, match="OPENAI_MODEL"):
        openai_models.openai_model()
    assert router_llm.default_chat_model() == "ollama://llama2:7b"


def test_openai_names_are_recognised(models_env):
    models_env("custom-name", "")
    for name in ("custom-name", "gpt-4o", "gpt-6-luna", "o3"):
        assert openai_models.is_openai_model_name(name)
    for name in ("api://gpt-4o", "ollama://llama2:7b", "llama3", "claude-3-5-sonnet", "", None):
        assert not openai_models.is_openai_model_name(name)


def test_display_names():
    assert openai_models.openai_display_name("gpt-4o-mini") == "GPT-4o Mini"
    assert openai_models.openai_display_name("gpt-6-luna") == "GPT-6 Luna"
    assert openai_models.openai_display_name("custom") == "custom"


def test_reasoning_effort_controls_temperature(models_env):
    models_env("m", "")
    assert _client_kwargs("m") == {"model": "m", "openai_api_key": "sk-x", "temperature": 0}
    models_env("m", "", "none")
    assert _client_kwargs("m")["reasoning_effort"] == "none"
    assert _client_kwargs("m")["temperature"] == 0
    models_env("m", "", "low")
    assert "temperature" not in _client_kwargs("m")
    # A model the user configured separately keeps its plain settings.
    assert _client_kwargs("gpt-4o") == {"model": "gpt-4o", "openai_api_key": "sk-x", "temperature": 0}


def test_router_calls_the_env_model(models_env, monkeypatch):
    models_env("new-main", "new-mini")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    with patch.object(router_llm, "_config_settings", return_value={}), \
         patch("langchain_openai.ChatOpenAI") as chat:
        assert router_llm.select_router_model("ollama://llama2:7b", "", "C1").label == "new-mini"
    assert chat.call_args.kwargs["model"] == "new-mini"


def test_selected_gpt_model_routes_when_env_has_none(models_env):
    models_env()
    with patch.object(router_llm, "_config_settings", return_value={}), \
         patch("langchain_openai.ChatOpenAI") as chat:
        router_llm.select_router_model("api://gpt-6-luna", "sk-own", "C1")
    assert chat.call_args.kwargs["model"] == "gpt-6-luna"


def test_registry_and_presets_follow_the_environment(models_env):
    try:
        models_env("new-main", "new-mini")
        registry = importlib.reload(model_registry_service)
        assert {"new-main", "new-mini"} <= set(registry.MODELS_REGISTRY)
        assert not any(name.startswith("gpt-") for name in registry.MODELS_REGISTRY)
        assert registry.get_recommendations_for_preset("api")["SQL Generator"] == "new-main"

        models_env()
        registry = importlib.reload(model_registry_service)
        assert "SQL Generator" not in registry.get_recommendations_for_preset("api")
    finally:
        models_env("gpt-4o", "gpt-4o-mini")
        importlib.reload(model_registry_service)


def test_previously_saved_gpt_name_still_uses_the_users_own_key(models_env):
    models_env("new-main", "new-mini")
    with patch.object(model_selection_service, "MODELS_REGISTRY", {}):
        assert model_selection_service._runtime_model_name("gpt-4o") == "api://gpt-4o"


def test_no_gpt_model_name_is_hardcoded():
    """No string in the code is a GPT model id (docstrings may mention one)."""
    found = []
    for folder in ("app", "scripts"):
        for path in (ROOT / folder).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                        and re.fullmatch(r"(api://)?gpt-\d[\w.-]*", node.value.strip()):
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.value}")
    assert not found, "\n".join(found)
