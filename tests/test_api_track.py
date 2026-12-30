"""
External-API questions, run through the router's own _run_api_track so the
call between router_service and api_services is covered too. Only the LLM,
the HTTP requests and the database lookup are mocked.
"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services import api_services, router_service

TOOLS = [{"type": "function", "function": {"name": "Metal_Price", "description": "Metal prices",
                                           "parameters": {"type": "object", "properties": {}}}}]
CONNECTOR = SimpleNamespace(integration_name="Metal Price", base_url="https://metals.example", endpoint="/latest",
                            method="GET", auth_type="None", api_token=None)
FEEDBACK = "COMPANY FEEDBACK CONTEXT: quote prices in INR"


def _response(body):
    return SimpleNamespace(status_code=200, text="", json=lambda: body, raise_for_status=lambda: None)


def _ask(model_name, hint, llm=None, invoke=None, post=None):
    ctx = {"active_db_tools": TOOLS, "model_name": model_name, "session_id": "t", "custom_key": "k",
           "feedback_context": FEEDBACK}
    with patch.object(api_services, "visible_api_tools", return_value=[CONNECTOR]), \
         patch.object(api_services, "_resolve_model_runtime_settings", return_value={}), \
         patch.object(api_services, "is_safe_url", return_value=(True, "")), \
         patch.object(api_services, "openai_chat_model", return_value=llm or MagicMock()), \
         patch.object(api_services, "tracked_invoke", invoke or MagicMock()), \
         patch.object(api_services, "record_ollama_call"), \
         patch.object(api_services.time, "sleep"), \
         patch.object(api_services.requests, "post", post or MagicMock()), \
         patch.object(api_services.requests, "get", return_value=_response({"copper": 9000})) as get:
        return router_service._run_api_track("copper price?", ctx, hint_tool_name=hint), get


@pytest.mark.parametrize("model_name", ["gpt-4o-mini", "api://gpt-4.1"])
@pytest.mark.parametrize("hint,expected", [("Metal_Price", {"tool_choice": "Metal_Price"}), ("Metal Price", {"tool_choice": "Metal_Price"}),
                                           ("made_up", {})])
@pytest.mark.parametrize("preamble", ["", "Let me look that up."])
def test_cloud_model_calls_the_api(model_name, hint, expected, preamble):
    selection = SimpleNamespace(content=preamble, tool_calls=[{"name": "Metal_Price", "args": {}}])
    llm = MagicMock()
    llm.bind_tools.return_value.invoke.return_value = selection
    prompts = {}

    def invoke(_llm, messages, *, purpose, **kwargs):
        prompts[purpose] = messages[0].content
        return selection if purpose == "api_tool.selection" else SimpleNamespace(content="Copper is 9000.")

    result, get = _ask(model_name, hint, llm=llm, invoke=invoke)
    assert result["answer"] == "Copper is 9000."
    assert result["error"] is False
    assert result["sources"] == ["Metal Price<API>"]
    get.assert_called_once()
    llm.bind_tools.assert_called_once_with(TOOLS, **expected)
    assert FEEDBACK in prompts["api_tool.answer_refinement"]


@pytest.mark.parametrize("arguments", [{"metal": "copper"}, '{"metal": "copper"}'])
def test_ollama_model_calls_the_api(arguments):
    post = MagicMock(side_effect=[
        _response({"message": {"content": "", "tool_calls": [
            {"function": {"name": "Metal_Price", "arguments": arguments}}]}}),
        _response({"message": {"content": "Copper is 9000."}}),
    ])
    result, get = _ask("ollama://llama3.1", "Metal_Price", post=post)
    assert result["answer"] == "Copper is 9000."
    assert get.call_args.kwargs["params"] == {"metal": "copper"}


def test_no_matching_tool_points_to_the_admin():
    none = SimpleNamespace(content="ERROR: No matching workflow tool", tool_calls=[])
    result, get = _ask("gpt-4o-mini", "", invoke=lambda *a, **k: none)
    assert "contact your administrator" in result["answer"]
    assert result["error"] is True
    get.assert_not_called()
