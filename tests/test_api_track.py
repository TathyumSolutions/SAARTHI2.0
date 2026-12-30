"""
Questions answered through a registered external API tool.

router_service._run_api_track passed arguments that
ask_dynamic_model_with_tools did not accept, so every one of these
questions failed before any API was called.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.services import api_services, router_service

TOOL_NAME = "Copper_Price_API"
TOOLS = [{"type": "function", "function": {"name": name, "description": "d", "parameters": {"type": "object", "properties": {}}}}
         for name in (TOOL_NAME, "Weather_API")]
CONNECTOR = SimpleNamespace(integration_name="Copper Price API", base_url="https://api.example.com", endpoint="/copper",
                            method="GET", auth_type="None", api_token=None)


def _run(model_name, hint="Copper Price API", feedback="", selection_content="", ollama_replies=()):
    """Runs the API track with the model and the network faked."""
    llm = MagicMock()
    llm.bind_tools.return_value = llm
    selection = SimpleNamespace(tool_calls=[{"name": TOOL_NAME, "args": {}}], content=selection_content)
    llm.invoke.return_value = selection
    refinements = []

    def tracked(_llm, messages, *, purpose, **_):
        if purpose == "api_tool.selection":
            return selection
        refinements.append(messages)
        return SimpleNamespace(content="Copper is 9,000 USD.")

    with patch.object(api_services, "ApiConnector") as connector, \
         patch.object(api_services, "_resolve_model_runtime_settings", return_value={}), \
         patch.object(api_services, "openai_chat_model", return_value=llm), \
         patch("langchain_anthropic.ChatAnthropic", return_value=llm), \
         patch.object(api_services, "tracked_invoke", side_effect=tracked), \
         patch.object(api_services, "record_ollama_call"), \
         patch.object(api_services, "stream_manager"), \
         patch.object(api_services.time, "sleep"), \
         patch.object(api_services, "is_safe_url", return_value=(True, "")), \
         patch.object(api_services.requests, "post") as post, \
         patch.object(api_services.requests, "get") as get:
        connector.query.filter_by.return_value.all.return_value = [CONNECTOR]
        get.return_value = MagicMock(status_code=200, text="{}", json=lambda: {"price": 9000})
        post.return_value.json.side_effect = list(ollama_replies)
        result = router_service._run_api_track("Copper price?", {
            "active_db_tools": TOOLS, "model_name": model_name, "session_id": "s", "custom_key": "sk-x",
            "feedback_context": feedback,
        }, hint_tool_name=hint)
    return SimpleNamespace(result=result, get=get, post=post, llm=llm, refinements=refinements)


@pytest.mark.parametrize("model_name", ["gpt-4o", "api://gpt-4o", "api://claude-3-5-sonnet"])
def test_cloud_models_call_the_api_and_answer(model_name):
    run = _run(model_name)
    run.get.assert_called_once()
    assert run.result["answer"] == "Copper is 9,000 USD."
    assert run.result["tool_call"]["tool_name"] == "Copper Price API"
    assert run.result["error"] is False


def test_api_is_called_when_the_model_adds_text_to_its_tool_choice():
    """Claude returns its tool choice as content blocks, never as empty text."""
    run = _run("api://claude-3-5-sonnet", selection_content=[{"type": "tool_use", "name": TOOL_NAME}])
    run.get.assert_called_once()
    assert run.result["answer"] == "Copper is 9,000 USD."


def test_local_model_tool_call_is_understood():
    run = _run("ollama://llama3.1:8b", ollama_replies=[
        {"message": {"content": "", "tool_calls": [{"function": {"name": TOOL_NAME, "arguments": {}}}]}},
        {"message": {"content": "Copper is 9,000 USD."}},
    ])
    run.get.assert_called_once()
    assert run.result["answer"] == "Copper is 9,000 USD."


def test_router_pick_is_forced_and_named_in_the_prompt():
    run = _run("gpt-4o")
    assert run.llm.bind_tools.call_args.kwargs["tool_choice"] == TOOL_NAME
    run = _run("api://gpt-4o")
    assert TOOL_NAME in run.llm.invoke.call_args.args[0][0].content


def test_unknown_router_pick_is_ignored():
    run = _run("gpt-4o", hint="Made Up Tool")
    assert "tool_choice" not in run.llm.bind_tools.call_args.kwargs
    assert run.result["answer"] == "Copper is 9,000 USD."


def test_past_feedback_reaches_the_answer_prompt():
    run = _run("gpt-4o", feedback="Always give the currency.")
    assert "Always give the currency." in run.refinements[0][0].content
