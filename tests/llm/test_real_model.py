"""
Saarthi's AI steps with a real model (configured in .env - see conftest.py).

- F15 "Real model picks the right sources": the router's real tool choice
  for one database, one spreadsheet, one document and one general
  question. The data-source tracks themselves are replaced by recorders,
  so only the model's routing decision is under test - no database,
  spreadsheet engine or vector store is needed.
- F20 "General knowledge question": answered directly, with no data source.
- F28 "Follow-up with a real model": "and for 2024?" is rewritten into a
  stand-alone question that keeps the first question's measure and filter.
"""
from unittest.mock import patch

import pytest

# What the user can see: a lending database, the agent commission card
# (spreadsheet) and the NPA policy (document), as Saarthi's router menu
# describes them.
ROUTER_MENU = {"routing_menu": {"instructions": "", "datasources": {
    "DB": {"description": "Lending database (lending_demo_db): loans, customers, branches, repayments.",
           "tables": {
               "loans": {"description": "One row per loan account.", "row_count": 120000, "columns": [
                   {"name": "loan_account_number", "data_type": "text", "meaning": "Loan account id"},
                   {"name": "loan_status", "data_type": "text", "meaning": "Active, Closed, Written-off"},
                   {"name": "disbursed_amount", "data_type": "numeric", "meaning": "Amount disbursed (INR)"},
                   {"name": "disbursement_date", "data_type": "date", "meaning": "Date disbursed"},
                   {"name": "branch_id", "data_type": "int", "meaning": "Branch that sourced the loan"}]},
               "customers": {"description": "One row per borrower.", "row_count": 90000, "columns": [
                   {"name": "customer_id", "data_type": "int", "meaning": "Customer id"},
                   {"name": "kyc_status", "data_type": "text", "meaning": "Verified, Pending"}]},
               "branches": {"description": "Branch master.", "row_count": 120, "columns": [
                   {"name": "branch_id", "data_type": "int", "meaning": "Branch id"},
                   {"name": "region", "data_type": "text", "meaning": "North, South, East, West"}]},
           }},
    "SPREADSHEET": {"description": "Uploaded spreadsheets.", "tables": {
        "agent_commission_slabs": {"description": "Agent commission card: commission rate (%) by product and volume slab.",
                                   "columns": [{"name": "product_code"}, {"name": "slab"}, {"name": "commission_rate_pct"}]}}},
    "FILES": {"description": "Uploaded documents.", "vector_store_info": {"documents": [
        {"document_code": "DOC-NPA", "name": "npa_provisioning_norms.docx",
         "description": "NPA classification and provisioning policy: asset classes, provisioning rates, income recognition on NPAs."}]}},
    "API": {"description": "Registered APIs.", "registered_tools": []},
}}}

TRACKS = {"query_database": "DB", "query_spreadsheet_data": "SPREADSHEET",
          "search_documents": "FILES", "call_external_api": "API",
          "answer_general_knowledge_tool": "GENERAL"}


@pytest.fixture
def routed(app, user, model_name):
    """Ask the router a question; returns (tracks it chose, its result)."""
    from app.services import router_service

    def ask(question):
        chosen = []

        def recorder(name):
            def run(args, ctx):
                chosen.append(TRACKS[name])
                return {"answer": f"(stub answer from {TRACKS[name]})", "sql": None, "table": [], "chart": {},
                        "insights": [], "steps": [], "router_decision": TRACKS[name], "format": "text"}
            return run

        stubs = {name: recorder(name) for name in TRACKS}
        with patch.object(router_service, "_load_router_config", return_value=ROUTER_MENU), \
             patch.object(router_service, "fetch_and_translate_tools", return_value=[]), \
             patch.dict(router_service.TOOL_DISPATCH, stubs):
            result = router_service.RouterService().get_smart_response(
                question, model_name=model_name, session_id="llm-test", user_id=user.id)
        return chosen, result
    return ask


@pytest.mark.parametrize("question, track", [
    ("How many loans are in each status, and what is their total disbursed amount?", "DB"),
    ("What commission rate does the agent commission card give for personal loans in slab 3?", "SPREADSHEET"),
    ("According to our NPA provisioning policy, how must interest income on NPA accounts be treated?", "FILES"),
], ids=["database", "spreadsheet", "document"])
def test_router_picks_the_right_source(routed, question, track):
    chosen, result = routed(question)
    assert chosen, f"no data source chosen; answered directly: {str(result.get('answer'))[:200]}"
    assert track in chosen, f"expected {track}, router chose {chosen}"


def test_general_question_is_answered_without_a_data_source(routed):
    chosen, result = routed("What is the capital of France?")
    assert set(chosen) <= {"GENERAL"}, f"a data source was queried: {chosen}"
    assert result.get("router_decision") == "GENERAL"
    assert "paris" in str(result.get("answer") or "").lower(), result.get("answer")


def test_follow_up_is_rewritten_with_the_first_questions_context(app, user, model_name):
    from app.services.conversation_context import rewrite_standalone
    from app.services.router_llm import select_router_model
    from app.services.router_service import _router_text

    router_model = select_router_model(model_name, "", None)
    history = [{"role": "user", "content": "What was the total disbursed amount by region in 2023?"},
               {"role": "assistant", "content": "North 1,240 Cr, South 980 Cr, East 610 Cr, West 450 Cr."}]
    rewritten = rewrite_standalone(
        "and for 2024?", history,
        lambda messages: _router_text(router_model, messages, purpose="test.follow_up"))
    text = rewritten.lower()
    assert rewritten != "and for 2024?", "the follow-up was not rewritten"
    assert "2024" in text and "disburs" in text and "region" in text, rewritten


def test_no_source_covers_the_question(routed):
    """F15: a question none of the connected sources can answer is not sent
    to a data source as if it could - the answer says it is not covered."""
    chosen, result = routed("How many employees joined our Singapore office in March, by department?")
    answer = str(result.get("answer") or "").lower()
    covered_words = ("no ", "not ", "don't", "cannot", "can't", "unable", "isn't", "doesn't")
    assert not chosen or any(w in answer for w in covered_words), \
        f"router chose {chosen} and answered: {answer[:200]}"


def test_unknown_business_term_is_asked_about_or_assumed(routed):
    """F22: an unknown term is not silently mapped to a column."""
    chosen, result = routed("What is our total zorbex exposure by branch?")
    answer = str(result.get("answer") or "").lower()
    assert "zorbex" in answer or "clarif" in answer or "assum" in answer or "not" in answer, answer[:200]
