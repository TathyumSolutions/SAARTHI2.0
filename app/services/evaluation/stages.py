"""The 20 stages of a query an evaluator can be attached to.

A query runs top to bottom. The router sends it to one or more of the four
lanes (database, documents, API, spreadsheet); with more than one lane the
lanes run in parallel and the result combiner joins their results.

`recorded` lists the fields the simulator stores for the stage (see
trace.py); an evaluator reads them as "<stage>.<field>", for example
"sql_generator.sql" or "execution.row_count".
"""

ROUTES = ("DB", "FILES", "API", "SPREADSHEET", "MULTI", "GENERAL")
ROUTE_LABELS = {"DB": "Database", "FILES": "Documents", "API": "API", "SPREADSHEET": "Spreadsheet",
                "MULTI": "Multi-source", "GENERAL": "General"}

LANES = (
    ("entry", "Question and routing"),
    ("db", "Database lane"),
    ("docs", "Documents lane"),
    ("api", "API lane"),
    ("sheet", "Spreadsheet lane"),
    ("answer", "Answer and checks"),
)

STAGES = [
    {"key": "question", "name": "Question", "lane": "entry",
     "recorded": ["question", "params", "length", "unfilled_placeholders"],
     "description": "The question as asked, with {{placeholders}} filled from the dataset's params.",
     "columns": ["expected_clarification"]},
    {"key": "input_guardrails", "name": "Input guardrails", "lane": "entry",
     "recorded": ["checks", "action", "findings"],
     "description": "Each input check, the engine that ran it, its findings and action.",
     "columns": ["expected_guardrail_action"]},
    {"key": "routing", "name": "Routing", "lane": "entry",
     "recorded": ["route", "tools", "sub_questions", "hinted_sources", "model"],
     "description": "Tools the router chose, the sub-question each answers and the tables, documents or API it hinted.",
     "columns": ["expected_route", "expected_sources"]},
    {"key": "query_simplifier", "name": "Query simplifier", "lane": "db",
     "recorded": ["original", "simplified"],
     "description": "The question before and after the simplifier rewrote it for SQL generation.",
     "columns": ["expected_simplified"]},
    {"key": "query_sense", "name": "Query Sense", "lane": "db",
     "recorded": ["tables", "columns", "joins", "filters", "aggregations", "assumptions", "plan"],
     "description": "The plan: tables, columns, joins, filters, aggregations and any assumption noted.",
     "columns": ["expected_tables", "expected_columns", "expected_logic"]},
    {"key": "query_validator", "name": "Query validator", "lane": "db",
     "recorded": ["valid", "issues", "result"],
     "description": "The validator's verdict on the plan and the issues it raised.",
     "columns": ["expected_valid"]},
    {"key": "sql_generator", "name": "SQL generator", "lane": "db",
     "recorded": ["sql", "retries", "validation"],
     "description": "The SQL generated, how many retries it took and the model that wrote it.",
     "columns": ["reference_sql", "expected_logic"]},
    {"key": "execution", "name": "Execution", "lane": "db",
     "recorded": ["columns", "rows", "row_count", "error"],
     "description": "Rows and columns the SQL returned, the row count, time and any error.",
     "columns": ["reference_sql", "expected_result", "compare"]},
    {"key": "insights", "name": "Insights and chart", "lane": "db",
     "recorded": ["insights", "chart", "format"],
     "description": "Insights written from the rows, the chart spec and the output format.",
     "columns": ["expected_chart"]},
    {"key": "doc_retrieval", "name": "Document retrieval", "lane": "docs",
     "recorded": ["chunks", "documents"],
     "description": "Passages retrieved, in rank order, and the documents they came from.",
     "columns": ["expected_documents", "expected_facts"]},
    {"key": "doc_answer", "name": "Document answer", "lane": "docs",
     "recorded": ["answer", "documents"],
     "description": "The answer written from the passages and the documents it cites.",
     "columns": ["expected_answer", "expected_facts"]},
    {"key": "tool_call", "name": "Tool selection and call", "lane": "api",
     "recorded": ["tool", "method", "url", "parameters", "status_code", "error"],
     "description": "The API tool, method and parameters (secrets masked), HTTP status and time.",
     "columns": ["expected_tool"]},
    {"key": "api_answer", "name": "API answer", "lane": "api",
     "recorded": ["payload", "answer"],
     "description": "The API payload (redacted) and the answer written from it.",
     "columns": ["expected_facts"]},
    {"key": "sheet_plan", "name": "Spreadsheet plan", "lane": "sheet",
     "recorded": ["plan", "tables", "filters"],
     "description": "The spreadsheet query plan: tables and filters.",
     "columns": ["expected_tables", "expected_logic"]},
    {"key": "sheet_result", "name": "Spreadsheet result", "lane": "sheet",
     "recorded": ["columns", "rows", "row_count", "answer"],
     "description": "Rows the plan returned and the answer written from them.",
     "columns": ["expected_result", "compare"]},
    {"key": "combiner", "name": "Result combiner", "lane": "answer",
     "recorded": ["tracks", "join_stats", "match_rate", "totals", "notes"],
     "description": "How the lanes' results were joined: keys, matched rows, totals and alignment notes.",
     "columns": ["expected_totals"]},
    {"key": "final_answer", "name": "Final answer", "lane": "answer",
     "recorded": ["answer", "columns", "rows", "row_count", "sources", "format", "data_text"],
     "description": "The answer text, table, sources and format the user sees.",
     "columns": ["expected_answer", "expected_facts", "must_not_contain", "expected_refusal"]},
    {"key": "output_guardrails", "name": "Output guardrails", "lane": "answer",
     "recorded": ["checks", "action", "status", "badge"],
     "description": "Output checks, masking and the verified / unverified badge.",
     "columns": ["expected_guardrail_action"]},
    {"key": "end_to_end", "name": "End to end", "lane": "answer",
     "recorded": ["duration_ms", "tokens", "cost_usd", "models", "fallbacks", "retries", "stage_timings"],
     "description": "Time per stage, tokens, cost, the model per step, fallbacks and retries.",
     "columns": []},
    {"key": "compare", "name": "A vs B (compare)", "lane": "answer",
     "recorded": ["answer_a", "answer_b", "status_a", "status_b"],
     "description": "Two final answers for one question, from two configurations or two runs.",
     "columns": []},
]

STAGE_KEYS = [s["key"] for s in STAGES]
STAGE_BY_KEY = {s["key"]: s for s in STAGES}

# The lanes each route runs; entry and answer stages run for every route.
ROUTE_LANES = {"DB": {"db"}, "FILES": {"docs"}, "API": {"api"}, "SPREADSHEET": {"sheet"}, "GENERAL": set(),
               "MULTI": {"db", "docs", "api", "sheet"}}

# LLM call purpose prefix -> stage (see app/services/llm_call_logger.py).
PURPOSE_STAGE = [
    ("router.decision", "routing"),
    ("router.result_combiner", "combiner"),
    ("router.multi_source_synthesis", "combiner"),
    ("query_simplifier", "query_simplifier"),
    ("query_sense", "query_sense"),
    ("sql_generator.narration", "final_answer"),
    ("sql_generator", "sql_generator"),
    ("query_formatter", "insights"),
    ("data_insight", "insights"),
    ("rag.answer", "doc_answer"),
    ("rag.", "doc_retrieval"),
    ("api_tool.selection", "tool_call"),
    ("api_tool.", "api_answer"),
    ("spreadsheet.plan", "sheet_plan"),
    ("spreadsheet.", "sheet_result"),
    ("general.answer", "final_answer"),
    ("guardrails.", "output_guardrails"),
]


def stage_for_purpose(purpose: str) -> str:
    p = (purpose or "").removeprefix("evaluation.")
    for prefix, stage in PURPOSE_STAGE:
        if p.startswith(prefix):
            return stage
    return "end_to_end"


def public_stages():
    return {"stages": STAGES, "lanes": [{"key": k, "name": n} for k, n in LANES],
            "routes": [{"key": r, "name": ROUTE_LABELS[r]} for r in ROUTES]}
