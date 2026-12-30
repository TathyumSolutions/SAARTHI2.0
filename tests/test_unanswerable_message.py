"""
A question that can't be answered must point the user to their
administrator - never "something went wrong", a raw error or a blank reply.
"""
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services import general_service, router_service, spreadsheet_query_service
from app.services.databridge_services import langgraph_agent
from app.services.router_llm import RouterModel

_MODEL = RouterModel(label="gpt-4o-mini", provider="openai", chat_model=MagicMock())
DB_CALL = {"name": "query_database", "args": {"question": "q", "tables": ["loans"]}}
SHEET_CALL = {"name": "query_spreadsheet_data", "args": {"question": "q", "tables": ["rates"]}}


def _assert_contact_admin(text):
    assert "contact your administrator" in text
    assert "configuration" in text
    assert "went wrong" not in text.lower()
    assert "boom" not in text


def _ask(tool_calls=None, content="", decision_error=None, dispatch=None):
    invoke = MagicMock(side_effect=decision_error,
                       return_value=SimpleNamespace(content=content, tool_calls=tool_calls or []))
    with patch.object(router_service, "classify_query_heuristic", return_value=None), \
         patch.object(router_service, "load_rag_config", return_value={}), \
         patch.object(router_service, "_load_router_config", return_value={}), \
         patch.object(router_service, "fetch_and_translate_tools", return_value=[]), \
         patch.object(router_service, "select_router_model", return_value=_MODEL), \
         patch.object(router_service, "tracked_invoke", invoke), \
         patch.object(router_service, "_log_query", return_value="Q1"), \
         patch.object(router_service, "_execute_tool_calls_parallel",
                      side_effect=lambda calls, ctx: [router_service._execute_tool_call(c, ctx) for c in calls]), \
         patch.dict(router_service.TOOL_DISPATCH, dispatch or {}):
        return router_service.RouterService().get_smart_response("total loans?", model_name="gpt-4o-mini")


def _crash(args, ctx):
    raise RuntimeError("boom")


@pytest.mark.parametrize("kwargs", [
    {"decision_error": RuntimeError("boom")},
    {"content": ""},
    {"tool_calls": [{"name": "not_a_tool", "args": {}}]},
    {"tool_calls": [DB_CALL], "dispatch": {"query_database": _crash}},
    {"tool_calls": [DB_CALL, SHEET_CALL],
     "dispatch": {"query_database": _crash, "query_spreadsheet_data": _crash}},
])
def test_router_points_to_the_admin(kwargs):
    _assert_contact_admin(_ask(**kwargs)["answer"])


def test_direct_answer_is_left_alone():
    assert _ask(content="Hello!")["answer"] == "Hello!"


def test_database_error_is_not_shown():
    state = {"user_query": "q", "error": "boom", "session_id": "1"}
    _assert_contact_admin(langgraph_agent.error_handler_node(state)["response"]["message"])
    _assert_contact_admin(langgraph_agent._compose_final_answer({"format": "error", "message": "boom"}))


def test_empty_database_result_is_still_reported_as_empty():
    message = "Query executed successfully but returned no results."
    assert langgraph_agent._compose_final_answer({"format": "table", "message": message}) == message


def test_general_and_spreadsheet_failures():
    with patch.object(general_service, "tracked_invoke", side_effect=RuntimeError("boom")), \
         patch.object(general_service, "openai_chat_model"):
        result = general_service.answer_general_knowledge("q", "gpt-4o-mini", "", "", [])
    _assert_contact_admin(result["answer"])
    assert result["error"] is True

    with patch.object(spreadsheet_query_service.spreadsheet_service, "list_all_tables",
                      side_effect=RuntimeError("boom")):
        result = spreadsheet_query_service.answer_from_spreadsheets("q", model_name="gpt-4o-mini")
    _assert_contact_admin(result["answer"])
    assert result["error"] is True
