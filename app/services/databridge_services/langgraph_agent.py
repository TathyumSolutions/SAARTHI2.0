"""
LangGraph Orchestrator - Connects all agents through StateGraph with Error Recovery
"""
from langgraph.graph import StateGraph, END
from .agent_state import DataBridgeState
from .agent_routers import validation_router, error_recovery_router, format_router
from app.services import model_routing_runtime as routing_runtime
from app.services.model_routing_service import RoutingError
from app.services.stream_manager import stream_manager
import time
from app.services.model_selection_service import get_model_for_step, get_step_credentials
from app.services.evaluation.recorder import step_model_override, traced_node
from app.services.databridge_services.result_summary import is_single_row, summarize_single_row
from app.services.user_messages import contact_admin_message

# Import all agents from the agents package
from .agents import (
    QuerySimplifierAgent,
    QuerySenseAgent,
    QueryValidatorAgent,
    SQLGeneratorAgent,
    QueryFormatterAgent,
    DataInsightGeneratorAgent,
    DataVisualizerAgent,
    ErrorDiagnosisAgent
)


# ===== Configuration =====
# Schema is no longer a static global file - each request builds it live
# from the querying user's own visible connections (see
# _build_schema_for_user below), matching the per-user/per-connection
# model used everywhere else.
EMPTY_SCHEMA = {"tables": {}}

LLM_BACKEND = {
    "type": "ollama",
    #"url": "http://ollama:11434/api/generate",
    "url": "http://ollama:11434/api/generate",
    "model": "llama3",
    "max_tokens": 1024,
    "temperature": 0.0,
    "timeout": 600,
    
}


# ===== Initialize Agents =====
# query_simplifier, query_sense, and query_validator are schema-dependent -
# a fresh instance is built per request (see run_data_bridge_agent, which
# stashes them under state["_agents"]) using the querying user's own
# introspected schema, instead of a single shared instance baked with one
# global schema at import time. Everything below is schema-independent and
# safe to share as a module-level singleton across requests.
# Module-level instances kept for callers outside the pipeline (e.g. the
# router's reuse path calls query_formatter.execute_query directly). The
# pipeline itself never uses them: agents store per-request state on
# themselves (model, custom_key), so run_data_bridge_agent builds a fresh
# set per request (_build_request_agents) - otherwise one user's model or
# API key could leak into another user's request running concurrently.
sql_generator = SQLGeneratorAgent(llm_backend=dict(LLM_BACKEND))

query_formatter = QueryFormatterAgent()

data_insight_generator = DataInsightGeneratorAgent()

data_visualizer = DataVisualizerAgent(
    llm_url=LLM_BACKEND["url"],
    model=LLM_BACKEND["model"],
    top_n=20
)

error_diagnosis = ErrorDiagnosisAgent()


# ===== Agent Node Functions =====
def _use_step_model(state: DataBridgeState, step_name: str) -> str:
    """Points the state at the model, and that model's API key, that this
    step runs on.

    The chat-bar model (requested_model_name) and its key
    (requested_custom_key) stay unchanged for the whole request. Each step
    resolves from them afresh, so one step's model or key never carries
    over to the next. Before, a step whose lookup returned nothing ran on
    whatever model the previous step had set, and every step used the
    chat-bar model's key, so a step set to GPT under Llama got no key."""
    requested = state.get("requested_model_name") or state.get("model_name")
    if state.get("requested_custom_key") is None:
        state["requested_custom_key"] = state.get("custom_key") or ""
    user_id = state.get("user_id", 1)

    # An evaluation run can set a model per step (Governance > Evaluators);
    # otherwise Model Routing decides, and when it is off the user's own
    # model selection applies.
    override = step_model_override(step_name)
    route = None if override else routing_runtime.activate_step(step_name, user_id=user_id)
    step_model = (override or (route.model if route else None)
                  or get_model_for_step(step_name, requested_main_model=requested, user_id=user_id)
                  or requested)
    state["model_name"] = step_model
    state["custom_key"] = get_step_credentials(
        step_model, requested, state["requested_custom_key"], user_id=user_id
    )
    print(f"[ModelSelection] {step_name} -> {step_model}")
    return step_model


def simplifier_node(state: DataBridgeState) -> DataBridgeState:
    """QuerySimplifierAgent node"""
    session_id = state.get("session_id", 1)

    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Query Simplifier Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    step_model = _use_step_model(state, "query_simplifier")
    query_simplifier = state["_agents"]["query_simplifier"]
    if step_model:
        query_simplifier.model_name = step_model
    return query_simplifier.execute(state)
    



def query_sense_node(state: DataBridgeState) -> DataBridgeState:
    """QuerySenseAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Query Sense Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    step_model = _use_step_model(state, "query_sense")
    query_sense = state["_agents"]["query_sense"]
    if step_model:
        query_sense.ollama_model = step_model
    state = query_sense.execute(state)
    routing_runtime.raise_if_stopped("query_sense")
    return state
  


def validator_node(state: DataBridgeState) -> DataBridgeState:
    """QueryValidatorAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Query Validator Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    _use_step_model(state, "query_validator")
    return state["_agents"]["query_validator"].execute(state)


def sql_generator_node(state: DataBridgeState) -> DataBridgeState:
    """SQLGeneratorAgent node"""
    session_id = state.get("session_id", 1)
    # This triggers the moment your terminal executes the generator block, before Ollama runs!
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "SQL Generator Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    _use_step_model(state, "sql_generator")
    state = state["_agents"]["sql_generator"].execute(state)
    routing_runtime.raise_if_stopped("sql_generator")
    return state
   


def query_formatter_node(state: DataBridgeState) -> DataBridgeState:
    """QueryFormatterAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Query Formatter Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    _use_step_model(state, "query_formatter")
    return state["_agents"]["query_formatter"].execute(state)


def insight_generator_node(state: DataBridgeState) -> DataBridgeState:
    """DataInsightGeneratorAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Data Insight Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )

    _use_step_model(state, "data_insight_generator")
    return state["_agents"]["data_insight_generator"].execute(state)


def visualizer_node(state: DataBridgeState) -> DataBridgeState:
    """DataVisualizerAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Data Visualizer Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    _use_step_model(state, "data_visualizer")
    return state["_agents"]["data_visualizer"].execute(state)


def error_diagnosis_node(state: DataBridgeState) -> DataBridgeState:
    """ErrorDiagnosisAgent node"""
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Error Diagnosis Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )
    _use_step_model(state, "error_diagnosis")
    return state["_agents"]["error_diagnosis"].execute(state)


def _join_names(names):
    """'a', 'a and b', 'a, b and c' - for plain-language step text."""
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]


def _compose_final_answer(state: DataBridgeState) -> str:
    """
    Build the natural-language answer shown to the user from what this
    request actually retrieved, instead of a generic template like "I have
    gathered data from multiple sources, yielding a total of N entries" that
    ignores what was actually found. Combines the real row/column shape of
    the result, the chart-worthiness note from DataVisualizerAgent (e.g.
    "this is a lookup mapping, here's the data as a table"), and 1-2 of the
    concrete insights already computed by DataInsightGeneratorAgent.
    """
    base_message = (state.get("message") or "").strip()
    fmt = state.get("format")

    # QuerySenseAgent flags this when the question named a specific metric
    # (e.g. "net value") that had no matching column, so it substituted a
    # different one (e.g. "quantity") to still produce an answer. Surfaced
    # up front, before anything else, so the substitution is never baked
    # silently into a confident-sounding answer - the user sees what was
    # actually computed vs. what they asked for.
    assumption_note = (state.get("assumption_note") or "").strip()

    if fmt == "error" or not state.get("columns"):
        # On an error base_message is the raw database error - never shown.
        base = base_message if base_message and fmt != "error" else contact_admin_message("the connected database")
        return f"Note: {assumption_note} {base}" if assumption_note else base

    columns = state.get("columns") or []
    row_count = state.get("row_count", 0)

    parts = []
    if assumption_note:
        parts.append(f"Note: {assumption_note}")

    # A single figure (a total, a count) is the answer itself - say it
    # plainly instead of "Retrieved 1 row across 1 column ..." plus chart
    # and statistics notes that have nothing to describe.
    data = state.get("data") or []
    if row_count == 1 and is_single_row(data):
        parts.append(summarize_single_row(data[0], columns))
        return " ".join(parts)

    # The answer is read by business users, so it leads with what the data
    # says - not its shape ("Retrieved N rows across M columns") or how the
    # chart was built. Those technical notes stay in the Chain of Thought
    # steps, and a truncated chart is already flagged under the chart itself.
    concrete_insights = [i.strip() for i in (state.get("insights") or []) if isinstance(i, str) and i.strip()]
    if concrete_insights:
        parts.append(" ".join(concrete_insights[:2]))
    elif row_count:
        result_word = "result" if row_count == 1 else "results"
        parts.append(f"Here {'is' if row_count == 1 else 'are'} the {row_count:,} {result_word} for your question.")
    elif base_message:
        parts.append(base_message)

    return " ".join(parts) if parts else (base_message or "No analysis found.")


def response_builder_node(state: DataBridgeState) -> DataBridgeState:
    """Build final response"""
    print(f"\n🤖 [ResponseBuilder] Building final response...")
    session_id = state.get("session_id", 1)
    stream_manager.push_step(
        session_id,
        {"event": "start", "title": "Response Builder Agent", "description": "Processing...", "is_sql": True},
        is_sql=True
    )

    qs_output = state.get("query_sense_output", {})
    execution_steps = qs_output.get("steps", [])

    response = {
        "query": state["user_query"],
        "simplified_query": state.get("simplified_query"),
        "qs_output": state.get("query_sense_output"),
        "validation": state.get("sql_validation"),
        "sql": state.get("generated_sql"),
        "format": state.get("format", "unknown"),
        "case": state.get("case"),
        "message": _compose_final_answer(state),
        "columns": state.get("columns", []),
        "row_count": state.get("row_count", 0),
        "data": state.get("data", []),
        "insights": state.get("insights", []),
        "visualizations": state.get("visualizations", []),
        "chart_configs": state.get("chart_configs", {"bar": {}, "line": {}, "pie": {}, "recommended": "bar"}),
        "steps": execution_steps
    }

    state["response"] = response
    state["current_step"] = "response_builder"

    print(f"✅ [ResponseBuilder] Response built successfully\n")
    return state


def error_handler_node(state: DataBridgeState) -> DataBridgeState:
    """Handle errors"""
    print(f"\n🤖 [ErrorHandler] Handling error...")
    
    error_msg = state.get("error", "Unknown error occurred")
    current_step = state.get("current_step", "unknown")
    recovery_attempts = state.get("recovery_attempt", 0)
    
    response = {
        "query": state["user_query"],
        "format": "error",
        "message": contact_admin_message("the connected database"),
        "error": error_msg,
        "current_step": current_step,
        "recovery_attempts": recovery_attempts
    }

    state["response"] = response
    state["current_step"] = "error_handler"

    print(f"✅ [ErrorHandler] Error handled (after {recovery_attempts} recovery attempts): {error_msg}\n")
    return state


# ===== Build StateGraph =====
def create_data_bridge_graph():
    """Create and compile the LangGraph StateGraph with Error Recovery"""
    workflow = StateGraph(DataBridgeState)
    
    # Add nodes
    workflow.add_node("simplifier", traced_node("simplifier", simplifier_node))
    workflow.add_node("query_sense", traced_node("query_sense", query_sense_node))
    workflow.add_node("validator", traced_node("validator", validator_node))
    workflow.add_node("sql_generator", traced_node("sql_generator", sql_generator_node))
    workflow.add_node("query_formatter", traced_node("query_formatter", query_formatter_node))
    workflow.add_node("insight_generator", traced_node("insight_generator", insight_generator_node))
    workflow.add_node("visualizer", traced_node("visualizer", visualizer_node))
    workflow.add_node("error_diagnosis", traced_node("error_diagnosis", error_diagnosis_node))
    workflow.add_node("response_builder", traced_node("response_builder", response_builder_node))
    workflow.add_node("error_handler", traced_node("error_handler", error_handler_node))
    
    # Set entry point
    workflow.set_entry_point("simplifier")
    
    # Add edges
    workflow.add_edge("simplifier", "query_sense")
    workflow.add_edge("query_sense", "validator")
    
    # Conditional: validator → sql_generator, query_formatter, error_diagnosis, or error_handler
    workflow.add_conditional_edges(
        "validator",
        validation_router,
        {
            "sql_generator": "sql_generator",
            "query_formatter": "query_formatter",
            "error_diagnosis": "error_diagnosis",
            "error_handler": "error_handler"
        }
    )
    
    # sql_generator → validator (for SQL validation)
    workflow.add_edge("sql_generator", "validator")
    
    # Conditional: query_formatter → insight_generator, response_builder, error_diagnosis, or error_handler
    workflow.add_conditional_edges(
        "query_formatter",
        format_router,
        {
            "insight_generator": "insight_generator",
            "response_builder": "response_builder",
            "error_diagnosis": "error_diagnosis",
            "error_handler": "error_handler"
        }
    )
    
    # Conditional: error_diagnosis → retry from appropriate step or error_handler
    workflow.add_conditional_edges(
        "error_diagnosis",
        error_recovery_router,
        {
            "sql_generator": "sql_generator",
            "query_sense": "query_sense",
            "query_formatter": "query_formatter",
            "error_handler": "error_handler"
        }
    )
    
    # insight_generator → visualizer
    workflow.add_edge("insight_generator", "visualizer")
    
    # visualizer → response_builder
    workflow.add_edge("visualizer", "response_builder")
    
    # response_builder → END
    workflow.add_edge("response_builder", END)
    
    # error_handler → END
    workflow.add_edge("error_handler", END)
    
    # Compile
    app = workflow.compile()
    print("✅ LangGraph StateGraph compiled with Error Recovery!")
    return app


# Create compiled graph
langgraph_app = create_data_bridge_graph()


def _build_schema_for_user(user_id: int, router_config: dict = None) -> dict:
    """
    This user's own introspected DB schema (populated live by
    generate_router_config()/introspect_databridge_db() - the same data
    the "Process" button on a database connection builds), converted into
    the shape the SQL agents below expect.

    If router_config (the routing menu dict router_service.py
    already computed for this same chat turn's routing decision) is
    passed in, reuses it instead of recomputing from scratch - avoids
    paying for a second full live introspection (DB connections, Qdrant,
    API tools, spreadsheets) within one turn. Falls back to computing it
    live via generate_router_config() when called without one - e.g. the
    CLI/dev entrypoint. Falls back to an empty schema (never raises) if
    this user has no DB datasource at all - same "degrade gracefully"
    behavior as the rest of the router.
    """
    try:
        from app.services.automated_metamind import generate_router_config, to_sql_agent_schema

        menu = router_config if router_config is not None else generate_router_config(user_id, use_cached_metadata=True)
        if not menu:
            return dict(EMPTY_SCHEMA)
        db_tables = menu.get("routing_menu", {}).get("datasources", {}).get("DB", {}).get("tables", {})
        relations = menu.get("routing_menu", {}).get("inferred_relations", [])
        return to_sql_agent_schema(db_tables, relations=relations)
    except Exception as e:
        print(f"⚠️ [SCHEMA] Could not load schema for user {user_id}: {e}")
        return dict(EMPTY_SCHEMA)


def _build_db_config_for_user(user_id: int):
    """
    Connection to actually RUN generated SQL against for this user - see
    resolve_query_execution_config()'s docstring. None means "no
    PostgreSQL connection registered", in which case QueryFormatterAgent
    falls back to its own default (the app's own database, for local/dev
    use) rather than this being treated as an error.
    """
    try:
        from app.services.automated_metamind import resolve_query_execution_config
        return resolve_query_execution_config(user_id)
    except Exception as e:
        print(f"⚠️ [SCHEMA] Could not resolve a query execution connection for user {user_id}: {e}")
        return None


def _build_request_agents(schema: dict, model_name: str) -> dict:
    """Every pipeline agent, instantiated for one request."""
    backend = {**LLM_BACKEND, "model": model_name}
    return {
        "query_simplifier": QuerySimplifierAgent(schema=schema, model_name=model_name, url=backend["url"]),
        "query_sense": QuerySenseAgent(schema=schema, ollama_model=model_name, ollama_url=backend["url"]),
        "query_validator": QueryValidatorAgent(schema=schema),
        "sql_generator": SQLGeneratorAgent(llm_backend=backend),
        "query_formatter": QueryFormatterAgent(),
        "data_insight_generator": DataInsightGeneratorAgent(),
        "data_visualizer": DataVisualizerAgent(llm_url=backend["url"], model=model_name, top_n=20),
        "error_diagnosis": ErrorDiagnosisAgent(),
    }


def _stream_pipeline(initial_state):
    """langgraph_app.stream(), ending with a clear message instead of an
    exception when Model Routing stops the question."""
    try:
        yield from langgraph_app.stream(initial_state)
    except RoutingError as exc:
        print(f"⛔ [ModelRouting] Pipeline stopped: {exc}")
        yield {"error_handler": {
            "error": str(exc), "error_message": str(exc),
            "response": {"format": "error", "message": str(exc), "error": str(exc)},
        }}


def run_data_bridge_agent(user_query: str, max_retries: int = 2,session_id: int = 1,model_name: str = None,custom_key: str = "",system_instructions: str = "", user_id: int = 1, router_config: dict = None, feedback_context: str = "", hint_tables: list = None) -> dict:
    """Run the Data Bridge agent with error recovery"""
    print(f"\n{'='*80}")
    print(f"🚀 Starting LangGraph Data Bridge Agent with Error Recovery")
    print(f"{'='*80}\n")
    print("RUN_DATA_BRIDGE MODEL =", model_name)
    # Fresh, request-scoped instances built from this user's own schema -
    # not shared module-level singletons, so concurrent requests from
    # different users never see each other's schema, model or API key.
    schema = _build_schema_for_user(user_id, router_config)
    db_config = _build_db_config_for_user(user_id)
    agents = _build_request_agents(schema, model_name or LLM_BACKEND["model"])

    stream_manager.push_step(
        session_id, 
        {
            "event": "start",
            "title": "Pipeline Entry",
            "description": f"User Request Received - Analyzing raw input parameter...",
            "is_sql": True
        }, 
        is_sql=True
    )
    time.sleep(0.2)
    stream_manager.push_step(
        session_id, 
        {
            "event": "complete",
            "title": "Pipeline Entry",
            "description": f"Input parameter successfully verified: '{user_query}'",
            "is_sql": True
        }, 
        is_sql=True
    )

    #initial_log = f"User Request Recieved - Analyzing raw input parameter: '{user_query}'"
    #stream_manager.push_step(session_id, initial_log, is_sql=False)

    initial_state = {
        "user_query": user_query,
        "model_name": model_name,
        "requested_model_name": model_name,
        "requested_custom_key": custom_key or "",
        "session_id": session_id,
        "user_id": user_id,
        "custom_key": custom_key,
        "system_instructions": system_instructions,
        "feedback_context": feedback_context,
        # Tables the router already identified from the live schema
        # metadata (router_service.py's query_database tool call) - read
        # by QuerySenseAgent as a starting hint, not a hard filter.
        "hint_tables": hint_tables or [],
        "_agents": agents,
        "db_config": db_config,
        "_step_before_validator": None,
        "steps": [],
        "simplified_query": None,
        "query_sense_output": None,
        "validation_result": None,
        "generated_sql": None,
        "sql_validation": None,
        "query_results": None,
        "row_count": 0,
        "columns": None,
        "data": None,
        "insights": None,
        "visualizations": None,
        "chart_configs": None,
        "current_step": "start",
        "error": None,
        "retry_count": 0,
        "max_retries": max_retries,
        "error_step": None,
        "error_diagnosis": None,
        "error_feedback": None,
        "step_retry_counts": {},
        "recovery_attempt": 0,
        "response": None,
        "format": None,
        "case": None,
        "message": None
    }
    
    streamed_steps = set()
    # Human-readable, execution-ordered record of each completed step -
    # streamed_steps (a set, so it can't preserve order or hold anything
    # but its own dedup keys) was previously dumped straight into the
    # final "steps" list via list(streamed_steps): unordered, and full of
    # raw internal keys like "sql_generator_11_completed" instead of the
    # node_title/desc actually computed below. This list mirrors what's
    # live-streamed to the user via stream_manager.push_step, in the same
    # "{title} - {description}" shape the frontend already parses for
    # every other track (spreadsheet/API/files).
    ordered_steps = []
    # Create a base dictionary to collect the live updates from the stream
    final_state = dict(initial_state)
    has_sql_executed = False
    #last_node_name = None

    # We change nothing inside your agents; we just watch the graph transition nodes live
    for chunk in _stream_pipeline(initial_state):
        for node_name, state_update in chunk.items():
            #if last_node_name and last_node_name != node_name:
            #    stream_manager.push_step(session_id, "DONE", is_sql=is_current_step_sql)
            #    time.sleep(0.05)

            final_state.update(state_update)
            
            chk_key = node_name.lower()

            is_current_step_sql = True
            
            # 1. DYNAMIC IS_SQL DETECTOR
            #is_current_step_sql = "generator" in chk_key or "validator" in chk_key or "formatter" in chk_key
            #if is_current_step_sql:
            has_sql_executed = True
            
            # 2. DYNAMIC NODE ROUTER (Keep your exact same matching blocks here)
            # Descriptions are read by business users in the Chain of Thought
            # panel: plain language, no SQL, schema terms or raw dicts. The
            # generated query stays available behind "View technical query".
            if "simplifier" in chk_key:
                node_title = "Query Simplifier Agent"
                val = final_state.get("simplified_query")
                desc = f"Read your question as \u201c{val}\u201d." if val else "Reading your question."

            elif "sense" in chk_key:
                node_title = "Query Sense Agent"
                qs_data = final_state.get("query_sense_output") or {}
                tables = [str(t).replace("_", " ") for t in (qs_data.get("tables") or [])]
                desc = f"Found the data needed in {_join_names(tables)}." if tables else "Looking for the data that answers this."

            elif "validator" in chk_key:
                node_title = "Query Validator Agent"
                validation = final_state.get("sql_validation") or final_state.get("validation_result") or {}
                passed = (validation.get("status") if isinstance(validation, dict) else str(validation or "passed")) != "failed"
                if not passed:
                    desc = "Spotted a problem with the query and is correcting it."
                elif final_state.get("generated_sql"):
                    desc = "Checked the query before running it."
                else:
                    desc = "Confirmed your question matches the available data."

            elif "generator" in chk_key and "insight" not in chk_key:
                node_title = "SQL Generator Agent"
                desc = ("Prepared the query to run against your database."
                        if final_state.get("generated_sql") else "Preparing the query.")

            elif "formatter" in chk_key:
                node_title = "Query Formatter Agent"
                rows = final_state.get("row_count", 0) or 0
                desc = (f"Retrieved {rows:,} result{'s' if rows != 1 else ''}."
                        if rows else "Ran the query; it returned no results.")

            elif "insight" in chk_key:
                node_title = "Data Insight Agent"
                count = len(final_state.get("insights") or [])
                desc = (f"Identified {count} key finding{'s' if count != 1 else ''}."
                        if count else "Reviewed the results for notable patterns.")

            elif "visualizer" in chk_key:
                node_title = "Data Visualizer Agent"
                chart_cfg = final_state.get("chart_configs") or {}
                recommended = chart_cfg.get("recommended")
                bundle_views = [v.get("tab") for v in (chart_cfg.get("bundle") or {}).get("views", [])]
                if bundle_views:
                    desc = f"Built {len(bundle_views)} views to explore the results: {', '.join(bundle_views)}."
                elif chart_cfg.get("chart_worthy") and recommended:
                    desc = f"Chose a {str(recommended).strip().lower()} chart to present the results."
                else:
                    desc = "Presented the results as a table."

            elif "builder" in chk_key or "response" in chk_key:
                node_title = "Response Builder Agent"
                desc = "Summarised the findings into your answer."

            elif "diagnosis" in chk_key:
                node_title = "Error Diagnosis Agent"
                desc = "Ran into a problem and is trying a different approach."

            else:
                node_title = f"{node_name.replace('_', ' ').title()} Agent"
                desc = "Working on your request."

            #last_node_name = node_name
            #step_key = f"{node_name}_started"
            run_id = len(streamed_steps)
            step_key = f"{node_name}_{run_id}_completed"
            #step_key = f"{node_name}_completed"

            # =========================================
            # STEP START EVENT
            # =========================================

            if step_key not in streamed_steps:
                stream_manager.push_step(
                    session_id,
                    {
                        "event": "complete",
                        "title": node_title,
                        "description": desc,
                        "is_sql": is_current_step_sql
                    },
                    is_sql=is_current_step_sql
                )
                streamed_steps.add(step_key)
                ordered_steps.append(f"{node_title} - {desc}")

                # Creates a clean pacing transition break on the frontend before the next node starts
                time.sleep(0.4)
            # Gives the UI time to register the new card framework
               

    # 1. Extract the clean result built by your ResponseBuilder node
    # This contains only the 'message', 'data', and 'chart_configs'
    time.sleep(0.15)  
    stream_manager.push_step(session_id, "DONE", is_sql=has_sql_executed)
    user_facing_response = final_state.get("response", {})

    print(f"\n{'='*80}")
    print(f"✅ LangGraph Data Bridge Agent Completed")
    print(f"   Recovery Attempts: {final_state.get('recovery_attempt', 0)}")
    print(f"{'='*80}\n")
    
    # 2. Return the split structure
    return {
        "chat_ui": {
            "answer": user_facing_response.get("message", "No analysis found."),
            "table": user_facing_response.get("data", []),
            "insights": user_facing_response.get("insights", []),
            "chart": user_facing_response.get("chart_configs", {}),
            "sql": final_state.get("generated_sql", "-- No SQL Generated --"),
            #"steps": final_state.get("steps", []),
            "steps": ordered_steps,
            "error": user_facing_response.get("format") == "error",
        },
        "cot_logs": final_state  # This is the "Everything" for your CoT section
    }
    
