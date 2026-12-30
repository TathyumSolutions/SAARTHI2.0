"""
Parts of the answer pipeline that can be checked without an AI model:
read-only SQL (F16), the spreadsheet query plan (F17), which documents are
searched (F18), the general-knowledge answer path (F20) and falling back
when a saved query no longer runs (F35). The AI's own judgement is tested
in tests/llm with a real model.
"""
from types import SimpleNamespace
from urllib.parse import urlparse

import pandas as pd
import pytest

from app import db
from app.models.query_log import QueryLog
from app.services import general_service, spreadsheet_query_service as sq, spreadsheet_service
from tests.test_database_processing import loans_db, needs_pg, PG  # noqa: F401
from tests.world import app, make_file, people  # noqa: F401

pytestmark = pytest.mark.filterwarnings("ignore")


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    import time
    monkeypatch.setattr(time, "sleep", lambda s: None)


@pytest.fixture(autouse=True)
def no_real_ai(monkeypatch):
    """These tests must never reach a real model, even when .env holds a key."""
    from langchain_openai.chat_models import base

    def refuse(*a, **k):
        raise RuntimeError("no AI model in this test")
    monkeypatch.setattr(base.BaseChatOpenAI, "_generate", refuse)
    monkeypatch.setattr(base.BaseChatOpenAI, "_agenerate", refuse, raising=False)


# ---------------------------------------------------------------- F16
@needs_pg
@pytest.mark.parametrize("sql", [
    "DELETE FROM loans",
    "UPDATE loans SET amount = 0",
    "DROP TABLE loans",
    "SELECT 1; DELETE FROM loans",
    "WITH gone AS (DELETE FROM loans RETURNING *) SELECT * FROM gone",
])
def test_read_only_no_data_changes(loans_db, sql):
    from app.services.databridge_services.agents.query_formatter_agent import QueryFormatterAgent
    u = urlparse(PG)
    config = {"host": u.hostname, "port": u.port or 5432, "dbname": loans_db.name, "user": u.username,
              "password": u.password}
    result = QueryFormatterAgent().execute_query(sql, "remove the loans", db_config=config, with_insights=False)
    if not sql.upper().startswith("SELECT"):
        assert result.get("status") == "error", result
    # Whatever is reported, no row was changed.
    import psycopg2
    with psycopg2.connect(**config) as c, c.cursor() as cur:
        cur.execute("SELECT count(*), sum(amount) FROM loans")
        assert cur.fetchone() == (3, 3900)


# ---------------------------------------------------------------- F17
@pytest.fixture
def sheets(tmp_path, monkeypatch):
    monkeypatch.setattr(spreadsheet_service, "SPREADSHEET_FOLDER", str(tmp_path / "sheets"))
    monkeypatch.setattr(spreadsheet_service, "MANIFEST_FILE", str(tmp_path / "sheets" / "manifest.json"))
    sales = pd.DataFrame({
        "region": ["North", "North", "South", "South", "East", "West", "West"],
        "product": ["A", "B", "A", "B", "A", "A", "B"],
        "amount": [100, 50, 80, 120, 30, 200, 10],
        "year": [2024, 2024, 2024, 2023, 2024, 2024, 2024],
    })
    frames = {"sales": sales}
    monkeypatch.setattr(spreadsheet_service, "get_table_df", lambda name: frames[name].copy())
    available = {"sales": {"columns": [{"name": c} for c in sales.columns]}}
    return sales, available


def test_plan_runs_filters_group_by_sums_top_n_and_sort(sheets):
    sales, available = sheets
    plan = sq._validate_plan({
        "tables": ["sales"],
        "filters": [{"table": "sales", "column": "year", "op": "==", "value": 2024}],
        "group_by": ["region"],
        "aggregations": [{"column": "amount", "func": "sum", "as": "total"}],
        "sort_by": {"column": "total", "ascending": False},
        "limit": 3,
    }, available)
    got = sq._execute_plan(plan).reset_index(drop=True)
    expected = (sales[sales.year == 2024].groupby("region", as_index=False)["amount"].sum()
                .rename(columns={"amount": "total"}).sort_values("total", ascending=False).head(3)
                .reset_index(drop=True))
    pd.testing.assert_frame_equal(got, expected)
    assert got["region"].tolist() == ["West", "North", "South"]


def test_invented_column_name_is_handled(sheets):
    _, available = sheets
    with pytest.raises(sq.PlanValidationError, match="'revenue' not found"):
        sq._validate_plan({"tables": ["sales"], "aggregations": [{"column": "revenue", "func": "sum"}]}, available)
    with pytest.raises(sq.PlanValidationError, match="Unknown table"):
        sq._validate_plan({"tables": ["salez"]}, available)


def test_invented_column_from_the_ai_gives_an_answer_not_a_crash(sheets, monkeypatch):
    _, available = sheets
    monkeypatch.setattr(spreadsheet_service, "list_all_tables",
                        lambda: [{"table": "sales", "columns": ["region", "product", "amount", "year"]}], raising=False)
    monkeypatch.setattr(sq, "_invoke_llm", lambda *a, **k: '{"tables": ["sales"], "aggregations": '
                                                           '[{"column": "revenue", "func": "sum"}]}')
    result = sq.answer_from_spreadsheets("Total revenue?", "gpt-4o-mini", session_id="t1", visible_tables=["sales"])
    assert isinstance(result, dict) and result.get("answer")


# ---------------------------------------------------------------- F18
def test_only_documents_the_user_may_see_are_searched(app, people, monkeypatch):
    from app.routes import datasource_routes
    from app.services import llm_service as llm_module
    asha, bob = people["asha"], people["bob"]
    make_file(asha, code="DOC-ASHA")
    make_file(bob, code="DOC-BOB", name="bob.pdf")
    service = datasource_routes.llm_service
    searched = []

    class Store:
        def __init__(self, *a, **k):
            pass

        def similarity_search(self, query, k=4, filter=None, **kw):
            searched.append(filter)
            return []
        similarity_search_with_score = similarity_search
        max_marginal_relevance_search = similarity_search

        def as_retriever(self, search_kwargs=None, **kw):
            searched.append((search_kwargs or {}).get("filter"))
            return SimpleNamespace(invoke=lambda q: [], get_relevant_documents=lambda q: [])

    monkeypatch.setattr(llm_module, "QdrantClient", lambda *a, **k: object())
    monkeypatch.setattr(llm_module, "QdrantVectorStore", Store)
    service.answer_from_docs("What is the refund policy?", "gpt-4o-mini", session_id="d1", user_id=bob.id)
    codes = {str(c) for f in searched if f is not None for c in getattr(f.must[0].match, "any", [])}
    assert searched, "no document search ran"
    assert codes == {"DOC-BOB"}, f"searched documents {codes}"

    # A user with no documents gets a plain answer and nothing is searched.
    searched.clear()
    olga = people["olga"]
    result = service.answer_from_docs("What is the refund policy?", "gpt-4o-mini", session_id="d2", user_id=olga.id)
    assert "contact your administrator" in result["answer"] and searched == []


# ---------------------------------------------------------------- F20
def test_general_service_answer_path(app, monkeypatch):
    monkeypatch.setattr(general_service, "tracked_invoke", lambda llm, messages, **k: SimpleNamespace(content="Paris"))
    steps = []
    result = general_service.answer_general_knowledge("Capital of France?", "gpt-4o-mini", "", "", steps, "g1")
    assert result["answer"] == "Paris" and result["sql"] is None and result["table"] == []
    assert steps                                                    # its steps were reported

    def broken(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(general_service, "tracked_invoke", broken)
    result = general_service.answer_general_knowledge("Capital of France?", "gpt-4o-mini", "", "", [], "g2")
    assert "contact your administrator" in result["answer"]                   # handled, not raised


# ---------------------------------------------------------------- F35
def test_saved_sql_that_fails_after_a_schema_change_falls_back_to_a_fresh_answer(app, people, monkeypatch):
    from app.services import router_service
    asha = people["asha"]
    liked = QueryLog(query_code="Q0000001", user_id=asha.id, company_code="ACME", question="Total loans by branch",
                     router_decision="DB", main_query="SELECT branch, sum(amt) FROM loans GROUP BY branch",
                     feedback_type="like")
    db.session.add(liked)
    db.session.commit()
    monkeypatch.setattr(router_service, "load_rag_config", lambda: {"self_learning": {"enabled": True}})
    monkeypatch.setattr(router_service, "_find_reusable_query", lambda *a, **k: (liked, 0.97, "DB"))
    monkeypatch.setattr(router_service, "REUSE_DISPATCH",
                        {"DB": lambda *a, **k: {"error": True, "answer": 'column "amt" does not exist'}})
    reached = []

    class FreshRouting(Exception):
        pass

    def fresh(*a, **k):
        reached.append("fresh routing")
        raise FreshRouting()
    monkeypatch.setattr(router_service, "_load_router_config", fresh)
    try:
        router_service.RouterService().get_smart_response("Total loans by branch", "gpt-4o-mini", "s35", user_id=asha.id)
    except FreshRouting:
        pass
    assert reached == ["fresh routing"]


# ---------------------------------------------------------------- F21
def test_combined_answer_reports_every_source():
    from unittest.mock import patch
    from app.services import router_service
    from tests import test_router_result_combiner as combo
    logged = {}

    def fake_log_query(user_id, company_code, question, router_decision, answer, strategy, sources, main_query, **k):
        logged["sources"] = sources
        return "Q0001"
    dispatch = dict(router_service.TOOL_DISPATCH)
    dispatch["query_database"] = lambda args, ctx: dict(combo.DB_RESULT)
    dispatch["query_spreadsheet_data"] = lambda args, ctx: dict(combo.SHEET_RESULT)
    with patch.object(router_service, "tracked_invoke", side_effect=combo._fake_tracked_invoke), \
         patch.object(router_service, "TOOL_DISPATCH", dispatch), \
         patch.object(router_service, "_load_router_config", return_value={"routing_menu": {"datasources": {}}}), \
         patch.object(router_service, "fetch_and_translate_tools", return_value=[]), \
         patch.object(router_service, "load_rag_config", return_value={"self_learning": {"enabled": False}}), \
         patch.object(router_service, "_build_router_messages", return_value=[]), \
         patch.object(router_service, "_log_query", side_effect=fake_log_query), \
         patch.object(router_service, "_generate_chart_for_merged_table", return_value={}), \
         patch.object(router_service, "select_router_model", return_value=combo._FAKE_ROUTER_MODEL):
        response = router_service.RouterService().get_smart_response(combo.QUESTION, session_id="s21")
    expected = {"loans<Database>", "agent_commission<Spreadsheet>"}
    assert set(response.get("sources") or []) == expected, response.get("sources")
    assert set(logged["sources"] or []) == expected


# ---------------------------------------------------------------- F22
def test_business_term_is_mapped_before_sql(monkeypatch):
    from app.services import data_source_finaliser as finaliser
    lookup = pd.DataFrame({"code": ["NPA", "STD", "SMA"],
                           "label": ["Non performing asset", "Standard", "Special mention account"]})
    monkeypatch.setattr(spreadsheet_service, "get_table_df", lambda name: lookup.copy())
    config = {"routing_menu": {"datasources": {"DB": {"tables": {"loans": {"columns": [
        {"name": "asset_class", "lookup_hint": {"lookup_table": "asset_classes", "code_column": "code",
                                                "label_columns": ["label"]}},
        {"name": "amount"},
    ]}}}}}}
    block = finaliser.finalize_data_source_strategy("Total amount of non performing loans by branch", config)
    assert block and "loans.asset_class" in block and "'NPA'" in block, block
    assert finaliser.finalize_data_source_strategy("Total amount by branch", config) is None


# ---------------------------------------------------------------- F16
def test_retry_on_sql_error():
    """A failing SQL run goes to error diagnosis, which sends it back to the
    SQL writer; after two retries of the same step it stops cleanly."""
    from app.services.databridge_services import agent_routers as routers
    failed_run = {"format": "error", "message": 'column "amt" does not exist', "row_count": 0}
    assert routers.format_router(dict(failed_run)) == "error_diagnosis"

    state = {"error_diagnosis": {"retry_from_step": "sql_generator"}, "error_step": "query_formatter"}
    assert routers.error_recovery_router(state) == "sql_generator"          # 1st retry
    assert routers.error_recovery_router(state) == "sql_generator"          # 2nd retry
    assert routers.error_recovery_router(state) == "error_handler"          # then stop

    bad_sql = {"generated_sql": "SELECT amt FROM loans", "sql_validation": {"status": "failed"},
               "retry_count": 0, "max_retries": 2}
    assert routers.validation_router(bad_sql) == "error_diagnosis"
    assert routers.validation_router({**bad_sql, "retry_count": 2}) == "error_handler"
    assert routers.validation_router({**bad_sql, "sql_validation": {"status": "Passed"}}) == "query_formatter"


@needs_pg
def test_result_formatter_picks_kpi_or_table(loans_db):
    from app.services.databridge_services.agents.query_formatter_agent import QueryFormatterAgent
    u = urlparse(PG)
    config = {"host": u.hostname, "port": u.port or 5432, "dbname": loans_db.name, "user": u.username,
              "password": u.password}
    agent = QueryFormatterAgent()
    one = agent.execute_query("SELECT sum(amount) AS total FROM loans", "total loans", db_config=config,
                              with_insights=False)
    assert one.get("format") == "kpi" and one.get("row_count") == 1, one
    many = agent.execute_query("SELECT * FROM loans ORDER BY 1", "list loans", db_config=config,
                               with_insights=False)
    assert many.get("format") in ("table", "multi_output", "chart") and many.get("row_count") == 3, many
