"""
Chain of Thought source details: the data sources the router picks are
described (type, name, description, key facts, sub-question) from the
user's router config - not just listed as step names.
"""
import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app.services import cot_details  # noqa: E402

ROUTER_CONFIG = {"routing_menu": {"datasources": {
    "DB": {"tables": {
        "loans": {"description": "Disbursed loans with branch, amount and status.", "row_count": 12480,
                  "columns": [{"name": c} for c in ["loan_id", "branch_code", "amount", "status", "disbursed_on",
                                                     "tenure", "rate", "officer", "product", "region"]]},
        "branches": {"description": "Branch master.", "row_count": 42, "columns": [{"name": "branch_code"}]},
    }},
    "FILES": {"vector_store_info": {"documents": [
        {"document_code": "DOC1", "name": "fair_practices_code.docx",
         "description": "Fair Practices Code - customer communication and grievance rules."},
        {"document_code": "DOC2", "name": "kyc_policy.docx", "description": "KYC/AML policy.",
         "attached_in_this_chat": True},
    ]}},
    "API": {"registered_tools": [
        {"name": "RBI Rates", "description": "Live RBI benchmark rates.", "method": "GET",
         "endpoint": "https://api.example.com/rates?api_key=***REDACTED***"},
    ]},
    "SPREADSHEET": {"tables": {
        "agent_commission_slabs": {"description": "Commission slabs per agent tier.", "row_count": 6,
                                   "columns": [{"name": "tier"}, {"name": "rate"}]},
    }},
}}}


def test_planned_sources_are_described_with_facts_and_sub_questions():
    calls = [
        {"name": "query_database", "args": {"question": "Disbursed amount by branch", "tables": ["Loans"]}},
        {"name": "query_spreadsheet_data", "args": {"question": "Lowest slab rate", "tables": ["agent_commission_slabs"]}},
    ]
    cards = cot_details.describe_planned_sources(calls, ROUTER_CONFIG)
    loans, slabs = cards
    assert loans["type"] == "Database table" and loans["name"] == "loans"
    assert loans["description"].startswith("Disbursed loans")
    assert loans["facts"] == ["10 columns: loan_id, branch_code, amount, status, disbursed_on, tenure, rate, officer, +2 more",
                              "12,480 rows"]
    assert loans["question"] == "Disbursed amount by branch"
    assert slabs["type"] == "Spreadsheet table" and slabs["facts"][-1] == "6 rows"


def test_documents_apis_and_general_knowledge():
    cards = cot_details.describe_planned_sources([
        {"name": "search_documents", "args": {"question": "Grievance timelines", "document_codes": ["DOC1", "DOC2", "NOPE"]}},
        {"name": "call_external_api", "args": {"question": "Current repo rate", "tool_name": "rbi rates"}},
        {"name": "answer_general_knowledge_tool", "args": {"question": "What is NPA?"}},
    ], ROUTER_CONFIG)
    assert [c["name"] for c in cards] == ["fair_practices_code.docx", "kyc_policy.docx", "RBI Rates", "General knowledge"]
    assert cards[1]["facts"] == ["attached in this chat"]
    assert cards[2]["facts"] == ["GET https://api.example.com/rates?api_key=***REDACTED***"]


def test_router_without_specific_picks_still_explains_the_scope():
    cards = cot_details.describe_planned_sources([
        {"name": "query_database", "args": {"question": "q"}},
        {"name": "search_documents", "args": {"question": "q", "document_codes": []}},
    ], ROUTER_CONFIG)
    assert cards[0]["name"] == "Tables in your database" and cards[0]["facts"] == ["2 table(s) available"]
    assert cards[1]["name"] == "All your documents" and cards[1]["facts"] == ["2 document(s) searched"]


def test_used_sources_from_tags_and_comparison_with_the_plan():
    planned = cot_details.describe_planned_sources(
        [{"name": "query_database", "args": {"question": "q", "tables": ["loans"]}}], ROUTER_CONFIG)
    used = cot_details.describe_used_sources(["loans<Database>"], ROUTER_CONFIG)
    assert cot_details.same_sources(planned, used)
    used = cot_details.describe_used_sources(["loans<Database>", "branches<Database>",
                                              "fair_practices_code.docx<Files>", "RBI Rates<API>"], ROUTER_CONFIG)
    assert [c["name"] for c in used] == ["loans", "branches", "fair_practices_code.docx", "RBI Rates"]
    assert used[1]["description"] == "Branch master."
    assert not cot_details.same_sources(planned, used)


def test_summary_line_and_robustness():
    cards = cot_details.describe_planned_sources(
        [{"name": "query_database", "args": {"tables": ["loans"]}}], ROUTER_CONFIG)
    assert cot_details.summary_line(cards) == "Using 1 data source: loans (database table)."
    assert cot_details.describe_planned_sources([{"name": "query_database", "args": {"tables": ["loans"]}}], None)[0]["name"] == "loans"
    assert cot_details.describe_planned_sources(None, ROUTER_CONFIG) == []
