"""Build docs/Saarthi_Feature_Test_Coverage.xlsx.

    python scripts/coverage_workbook/build.py

Inputs, all in the repository:
  docs/NBFC Lending Question Bank.docx, docs/Manufacturing Question Bank (2).docx,
  docs/LoanQestions.txt          -> Question Bank sheet
  tests/eval/catalogue, expected -> question test cases
  testcases.py (this folder)     -> feature test cases
  features, tests, bugs, plan    -> written in this file
Edit the lists here, not the .xlsx, so the next build keeps your change.
"""
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.formatting.rule import CellIsRule
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # repository root
sys.path[:0] = [str(HERE), str(ROOT)]
DOCS = ROOT / "docs"
OUT = DOCS / "Saarthi_Feature_Test_Coverage.xlsx"
F = "Arial"
HDR_FILL = PatternFill("solid", fgColor="1F3864")
HDR_FONT = Font(name=F, bold=True, color="FFFFFF", size=10)
BODY = Font(name=F, size=10)
BOLD = Font(name=F, size=10, bold=True)
WRAP = Alignment(wrap_text=True, vertical="top")
thin = Side(style="thin", color="BFBFBF")
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)
GREEN = PatternFill("solid", fgColor="C6EFCE")
AMBER = PatternFill("solid", fgColor="FFEB9C")
RED = PatternFill("solid", fgColor="FFC7CE")
GREY = PatternFill("solid", fgColor="E7E6E6")

# ---------------------------------------------------------------- features
# (area, feature, simple words, status, tested, tests, code coverage %, not tested, how to cover, test type, priority)
FEATURES = [
 # 1 Accounts & access
 ("Accounts & access", "Company Master (create companies)",
  "A platform super-admin creates a company (code, name, first admin email) before its staff can sign up.",
  "Working", "No", "-", None,
  "Creating a company; non-super-admin is refused; duplicate company code; first admin email is honoured at sign-up.",
  "Flask test client + in-memory SQLite (same pattern as test_alerts_and_subscriptions.py). Post to /api/platform/companies as super-admin and as normal user.",
  "API", "P2"),
 ("Accounts & access", "Sign up + email verification",
  "Users register with name, email, password and optional company code. They get a verification email; until they click it they cannot log in. A solo user becomes admin; the company's named first admin becomes admin; everyone else waits for approval.",
  "Working", "Partly", "tests/e2e/test_account_journeys.py (browser: sign up, verify from the email link, sign in). test_auth.py is empty TODO stubs; 2 of 4 error out", 38,
  "Expired or wrong token, resend verification, duplicate email, weak password. test_auth.py stubs still broken.",
  "Rewrite test_auth.py: patch send_email, register 3 kinds of user and assert role/status; verify with valid, wrong and expired token; resend-verification.",
  "API", "P1"),
 ("Accounts & access", "Log in / log out (JWT token)",
  "Email + password gives a 1-hour login token. Blocked when the email is not verified or the account is pending/rejected. Every login is written to the audit log.",
  "Working", "Partly", "tests/e2e/test_account_journeys.py (browser: sign in, wrong password, unverified, pending, sign out); test_pages_smoke.py (signed-out user sent to login)", 38,
  "Rejected account, last_login update, audit row, token expiry, rate limit on login.",
  "Flask test client. Mark user verified in the fixture, then assert 200 / 401 / 403 and the audit_logs row.",
  "API", "P1"),
 ("Accounts & access", "Approve / reject employees",
  "A company admin sees people waiting to join their company and approves or rejects them.",
  "Working", "Partly", "tests/e2e/test_account_journeys.py (browser: admin approves; other company's admin does not see the request)", 38,
  "Reject; non-admin refused by the API; audit row.",
  "Flask test client with two companies and three users.",
  "API", "P1"),
 ("Accounts & access", "Resource Mapping (sharing)",
  "An admin decides which colleague can use which database, spreadsheet, document, API or AI model. Rule: you see what you created plus what was shared with you - nothing else.",
  "Working", "Partly", "test_chat_session_resources.py (chat attachments can never be shared); tests/e2e/test_data_journeys.py (browser: admin shares a spreadsheet, only that colleague sees it)", 29,
  "Revoke, bulk grant, databases/files/APIs/models, chat routing honours grants, other company's admin cannot grant, non-admin refused.",
  "Flask test client + SQLite: create resources as user A, grant to B, call generate_router_config(B) and the list endpoints, assert visibility. This is the core tenant-isolation test.",
  "API + Security", "P1"),
 ("Accounts & access", "Daily AI budget per user",
  "Admin can set a daily spending limit per user per AI model.",
  "Partly built", "No", "-", 25,
  "Budget is saved but spend is never added up (no call passes model_configuration_id to the LLM logger), so the limit never triggers.",
  "Fix the wiring first, then: log calls with cost, assert the next call is refused after the budget is used.",
  "Unit + API", "P2"),

 # 2 Connect data
 ("Connect data", "Database connections (PostgreSQL)",
  "Add a company database by host, port, user and password. Test the connection, edit, delete. Saarthi reads its tables and columns so it can answer questions on them.",
  "Working", "Partly", "test_chat_session_resources.py (attachment path only)", 29,
  "Create, test, edit, delete; only creator or company admin may edit/delete; delete removes sharing rows; password is stored as typed (not encrypted).",
  "Postgres service in CI (docker or GitHub Actions 'services: postgres') loaded with demo_lending data. Flask client calls /api/databases/*, assert schema_metadata is filled.",
  "Integration", "P1"),
 ("Connect data", "'Process' a database (AI descriptions)",
  "One click: AI writes a plain description for every table and a meaning for every column, so the router picks the right tables.",
  "Working", "No", "-", 27,
  "Table COMMENTs written, column meanings saved, status becomes 'processed', read-only DB is skipped, error gives HTTP 502, all users with access get refreshed.",
  "Same Postgres service + a fake LLM returning fixed descriptions. Assert the COMMENT ON TABLE text and config.column_semantics.",
  "Integration", "P1"),
 ("Connect data", "Other database types (MySQL, Oracle, SQL Server, Snowflake, SAP HANA, BigQuery...)",
  "Shown in the menu and can be saved, but Saarthi only reads and queries PostgreSQL today.",
  "Partly built", "No", "-", None,
  "Saving works, but these connections never answer questions and give the user no message saying so.",
  "Short term: test that a non-PostgreSQL connection shows a clear 'not supported yet' status. Long term: one integration test per driver when support is added.",
  "API", "P2"),
 ("Connect data", "Spreadsheet upload (Excel / CSV)",
  "Upload a workbook; each sheet becomes a table. Saarthi finds the real header row (skips title rows), keeps units like % and Rs, and reads numbers stored as text.",
  "Working", "Yes", "test_spreadsheet_header_detection.py, test_spreadsheet_metadata.py; tests/e2e/test_data_journeys.py (browser: upload CSV, preview)", 86,
  "Replace/re-upload (PUT), delete, very large files, CSV encodings (UTF-16, Windows-1252), merged cells, password-protected files, empty sheets.",
  "Add fixture files to tests/fixtures/ and extend test_spreadsheet_metadata.py.",
  "Unit + API", "P2"),
 ("Connect data", "Document upload + 'Process' (PDF, Word, text)",
  "Upload documents, click Process: Saarthi splits them into pieces and indexes them so questions can be answered from them. View, download and delete them.",
  "Working", "Partly", "test_chat_session_resources.py, test_rag_config.py (settings only)", 15,
  "Splitting, embedding, writing to Qdrant, re-processing, delete removes the indexed pieces, unsupported file type rejected, size limit, view/download permissions.",
  "qdrant_client in ':memory:' mode + a fake embedding function (no model download). Upload a small PDF/DOCX fixture, process, assert chunk count; delete, assert zero.",
  "Integration", "P1"),
 ("Connect data", "API Integrations (register a REST API)",
  "Register an outside REST API (URL, method, token, description). Test it, save it as a tool the chat can call. Tokens are encrypted.",
  "Working", "No", "-", 21,
  "Save/test/delete tool; token encrypted at rest; private/internal addresses blocked (SSRF guard, 17% covered); only owner can delete.",
  "Flask client + 'responses' library to fake the outside API. Separate unit tests for app/utils/network_guard.py with localhost, 10.x, 169.254.x and DNS-rebinding cases.",
  "API + Security", "P1"),
 ("Connect data", "Attach files to one chat (+ button)",
  "Drop a file into a single chat; only you, in that chat, can use it. Deleting the chat deletes the file.",
  "Working", "Yes", "test_chat_session_resources.py", 83,
  "Many files at once, large files, attaching after the chat is renamed.",
  "Extend existing test file.",
  "API", "P3"),
 ("Connect data", "Data Sources page (Knowledge Base)",
  "One list of everything you can query, with an editable description and a Details popup (tables, columns, samples).",
  "Working", "Partly", "tests/e2e/test_data_journeys.py (browser: list shows own + shared only)", 33,
  "Description edit; Details popup (note: it re-reads the live database every time it opens - slow); filters and search.",
  "Flask client + SQLite; mock the introspection call for the Details popup.",
  "API", "P2"),

 # 3 Ask questions
 ("Ask questions", "Smart router (picks the right source)",
  "You ask in plain English. Saarthi decides whether to answer from a database, spreadsheet, document, API, general knowledge - or several at once.",
  "Working", "Yes", "test_router_strategy.py, test_router_llm.py, test_router_tool_merge.py, test_router_query_guards.py", 58,
  "Logic is tested with a fake AI. Not tested: how often the REAL model picks the right source.",
  "Harness built in tests/eval: 63 bank questions with reference answers and expected sources. Load the demo data, give one account the databases, cards and policies, then run python -m tests.eval.run_eval with each real model (nightly) and track the pass rate.",
  "AI evaluation", "P1"),
 ("Ask questions", "Database answers (AI writes SQL)",
  "An 8-step AI pipeline understands the question, picks tables, writes SQL, checks it, fixes errors, runs it and explains the result.",
  "Working", "Partly", "test_query_sense_*.py, test_llm_output_guards.py, test_single_figure_and_counting.py, test_step_model_credentials.py", 35,
  "Question understanding is well tested (86%). Not tested: SQL writer (19%), result formatter (16%), insight writer (20%), retry-on-error loop, whole pipeline against a real database.",
  "Record real model replies once, replay them with a fake LLM, run the full LangGraph against the CI Postgres with demo_lending; assert the SQL runs and the numbers match a hand-written SQL answer.",
  "Integration", "P1"),
 ("Ask questions", "Spreadsheet answers",
  "AI writes a small plan (filter, group, total, sort); Saarthi runs it on the spreadsheet with pandas. The data never goes into a database.",
  "Working", "Partly", "test_reusable_query.py, test_router_result_combiner.py (route level only)", 8,
  "Running the plan itself: filters, group-by, sums, top-N, sorting, bad or invented column names.",
  "Pure unit tests: hand JSON plans to the plan executor with small DataFrames. No AI needed - quick, high value.",
  "Unit", "P1"),
 ("Ask questions", "Document answers (search your files)",
  "Finds the most relevant parts of your uploaded documents and answers from them.",
  "Working", "No", "-", 15,
  "Retrieval, only searching documents the user may see, 'not found in documents' answer.",
  "In-memory Qdrant + fake embeddings + fake LLM; assert the right chunk is passed to the model and another user's document never is.",
  "Integration + Security", "P1"),
 ("Ask questions", "API answers (call a registered API)",
  "AI picks the right registered API, calls it and answers from the response.",
  "Broken", "No", "-", 9,
  "Every call fails: router_service._run_api_track passes feedback_context and hint_tool_name, which ask_dynamic_model_with_tools() does not accept (TypeError).",
  "Fix the function signature, then add a test: fake LLM returns a tool call, 'responses' fakes the API, assert the answer contains the API data.",
  "Unit + Integration", "P1"),
 ("Ask questions", "General questions",
  "Greetings, today's date, general knowledge - answered without company data.",
  "Working", "Partly", "Routing only (test_reusable_query.py, test_router_result_combiner.py)", 15,
  "The general_service answer path itself.",
  "Unit test with fake LLM.",
  "Unit", "P3"),
 ("Ask questions", "Combine answers from several sources",
  "Joins a database result with a spreadsheet (e.g. loans x commission slab) on matching values and computes new figures in code, not by AI guessing.",
  "Working", "Yes", "test_result_combiner.py, test_router_result_combiner.py, test_multi_synthesis_chart.py", 88,
  "3 or more sources; no shared column; very large tables.",
  "Extend test_result_combiner.py.",
  "Unit", "P2"),
 ("Ask questions", "Business-term lookup before SQL",
  "Turns words like a product or branch name into the codes the database uses, by looking them up in an uploaded master spreadsheet.",
  "Working", "No", "-", 10,
  "Everything in data_source_finaliser.py.",
  "Unit test with a small lookup DataFrame and a question containing a name.",
  "Unit", "P2"),
 ("Ask questions", "Placeholders in questions",
  "':as_of' is filled with today's date; other ':names' make Saarthi ask the user for the value.",
  "Working", "Yes", "test_query_placeholders.py, test_router_query_guards.py", None,
  "-", "Covered.", "Unit", "P3"),
 ("Ask questions", "Live 'Chain of Thought' steps",
  "While a question runs, the screen shows each step live (picking source, writing SQL...).",
  "Working", "Partly", "Run by the browser chat tests (tests/e2e), but the steps shown are not checked", 57,
  "That the right steps appear in order; known risk: with several server workers, the steps can be lost (kept in one process's memory).",
  "Unit test stream_manager publish/subscribe; SSE test with Flask client; one integration run with 2 gunicorn workers to show the risk.",
  "Unit + Integration", "P2"),
 ("Ask questions", "Charts with answers",
  "A readable chart is drawn automatically: top 5 bars, one colour, clear title, no misleading pie charts.",
  "Working", "Yes", "test_chart_readability_and_export.py, test_multi_synthesis_chart.py; tests/e2e/test_chat_journeys.py (browser: Chart.js draws the top 5)", 90,
  "Pie and line charts in the browser.",
  "Add fake-AI answers with those chart types to tests/e2e/server.py.",
  "UI", "P3"),
 ("Ask questions", "Download full result to Excel",
  "When the chat only shows part of a big result, a link downloads all rows as Excel (kept 7 days).",
  "Working", "Yes", "test_chart_readability_and_export.py; tests/e2e/test_chat_journeys.py (browser: download has all 7 rows)", 94,
  "Another user cannot download your export by guessing the link.",
  "Add one API test with two users.",
  "API + Security", "P2"),
 ("Ask questions", "Chat history (sidebar)",
  "Conversations are saved; reopen, rename or delete them from 'Recents'.",
  "Working", "Partly", "test_chat_session_resources.py (delete); tests/e2e/test_chat_journeys.py (browser: saved to Recents, reopens)", 34,
  "Rename; user A cannot read user B's chats.",
  "Flask client + SQLite with two users.",
  "API + Security", "P2"),
 ("Ask questions", "Follow-up questions remember the conversation",
  "'And for last year?' should use the previous question.",
  "Not built", "No", "-", None,
  "Chat history is never passed to the router, so every question stands alone.",
  "Decide if this is wanted; if built, add a router test with a 2-turn conversation.",
  "Unit", "P2"),
 ("Ask questions", "Suggested questions",
  "Saarthi suggests questions you can ask.",
  "Working", "No", "-", 34,
  "The /api/chat/suggestions endpoint.",
  "API test with fake LLM.",
  "API", "P3"),
 ("Ask questions", "Model picker in chat bar",
  "Choose the AI model in the chat bar; it stays in sync with Settings > Model Selection and is the model the pipeline really uses.",
  "Working", "Yes", "test_model_pipeline_sync.py, test_model_selection_priority.py; tests/e2e/test_chat_journeys.py (browser: saved model selected, new user picks one)", 54,
  "-", "Covered.", "API", "P3"),
 ("Ask questions", "Clear answers to 'how many' questions",
  "Counts distinct things (machines, not breakdown rows) and states a single number plainly.",
  "Working", "Yes", "test_single_figure_and_counting.py", None,
  "-", "Covered.", "Unit", "P3"),
 ("Ask questions", "Works with small local models (Ollama)",
  "Runs on free local models like Llama; cleans up their chatty or messy output.",
  "Working", "Yes", "test_llm_output_guards.py, test_query_sense_local_model.py, test_ollama_model_check.py", 99,
  "Real Ollama model run.",
  "Include one local model in the nightly AI evaluation.",
  "AI evaluation", "P3"),
 ("Ask questions", "Programmatic chat API (/api/v1/chat) + API Mode page",
  "Other systems can ask Saarthi questions over HTTP.",
  "Working", "No", "-", None,
  "Auth required, response shape, errors.",
  "Flask client test with a patched RouterService.",
  "API", "P2"),

 # 4 Self-learning
 ("Self-learning", "Like / Dislike with remarks",
  "Thumbs up or down on an answer, with an optional comment.",
  "Working", "Partly", "test_feedback_match_threshold.py (matching logic); tests/e2e/test_chat_journeys.py (browser: like and dislike-with-remarks saved against the query and user)", 34,
  "Known risk: with no readable login, feedback is saved as user 1.",
  "API test: a request without a token must be refused, not saved as user 1.",
  "API + Security", "P2"),
 ("Self-learning", "Reuse a liked answer without AI",
  "If a very similar question was liked before, Saarthi re-runs the saved SQL or plan directly - faster and cheaper.",
  "Working", "Yes", "test_reusable_query.py", None,
  "Saved SQL that no longer works after the database changes.",
  "Add a test where the replay fails and the normal pipeline takes over.",
  "Unit", "P2"),
 ("Self-learning", "Learn from past likes / dislikes and custom instructions",
  "Past feedback on similar questions (80%+ match) and your Query Instructions guide new answers.",
  "Working", "Yes", "test_feedback_match_threshold.py, test_query_sense_hint.py", None,
  "-", "Covered.", "Unit", "P3"),

 # 5 Models
 ("AI models", "Configure AI models",
  "Add OpenAI, Claude, Gemini or local Ollama models with your own key; set a default; validate and benchmark.",
  "Working", "Partly", "test_ollama_model_check.py, test_router_llm.py", 20,
  "Create/edit/delete, key is hidden in responses, global default, validate, benchmark.",
  "Flask client + SQLite; patch the provider calls.",
  "API", "P2"),
 ("AI models", "LLM Mapping (model per step)",
  "Pick a different model for each step of the pipeline, or auto-fill / use a preset.",
  "Working", "Yes", "test_step_model_credentials.py, test_model_selection_priority.py, test_model_pipeline_sync.py", 54,
  "Auto-fill and recommendations endpoints.",
  "Extend test_model_pipeline_sync.py.",
  "API", "P3"),
 ("AI models", "Model access grants",
  "Admins choose which users may use which model.",
  "Working", "Partly", "-", 25,
  "User without a grant cannot use the model.",
  "Covered by the Resource Mapping tests above (resource_type='llm').",
  "API + Security", "P2"),

 # 6 Reports & monitoring
 ("Reports & monitoring", "Query Logs page",
  "Every question, answer, source used and run type (question / alert / subscription), with a 'set up an alert' link.",
  "Working", "Partly", "tests/e2e/test_chat_journeys.py (browser: an asked question appears)", 17,
  "Filters, company vs own visibility.",
  "Flask client + SQLite with logs from two users and two companies.",
  "API", "P2"),
 ("Reports & monitoring", "LLM Calls page",
  "Every AI call with model, tokens, time and cost.",
  "Working", "Partly", "Logger used indirectly", 27,
  "List and summary endpoints, cost calculation.",
  "Unit test llm_call_logger pricing + API test for /api/llm-calls/summary.",
  "Unit + API", "P2"),
 ("Reports & monitoring", "Audit log",
  "Security trail: logins, sign-ups, approvals, new connections.",
  "Working", "No", "-", None,
  "That each important action writes one audit row.",
  "Assert audit_logs rows inside the auth / connection tests above.",
  "API", "P2"),
 ("Reports & monitoring", "Alerts & Subscriptions",
  "Re-run a saved question on a schedule. Alerts email when a rule is met ('sales below budget'); subscriptions email the result every time.",
  "Working", "Yes", "test_alerts_and_subscriptions.py, test_chat_no_subscribe.py; tests/e2e/test_alert_journey.py (browser: create alert from a new question)", 78,
  "Real email delivery, the docker scheduler service, daylight-saving changes.",
  "One integration test with a local SMTP catcher (e.g. MailHog) and 'flask run-due-jobs'.",
  "Integration", "P3"),
 ("Reports & monitoring", "Email sending",
  "Sends verification emails and alert/subscription emails.",
  "Working", "Partly", "Mocked inside test_alerts_and_subscriptions.py", 17,
  "SMTP settings, failure handling.",
  "Patch smtplib.SMTP and assert message headers and body.",
  "Unit", "P3"),

 # 7 Settings & tools
 ("Settings & tools", "Query Instructions",
  "Your own standing rules for answers (e.g. 'amounts in lakhs') and the match threshold for self-learning.",
  "Working", "Partly", "test_query_sense_hint.py (use of instructions)", 40,
  "Saving and reading them via /api/settings/query-instructions.",
  "API test.",
  "API", "P3"),
 ("Settings & tools", "RAG / document search settings",
  "Chunk size, how many results, self-learning on/off, LLM-call logging and prices.",
  "Working", "Partly", "test_rag_config.py", 40,
  "Saving via API writes the YAML file; invalid values rejected.",
  "API test writing to a temp copy of rag_config.yaml.",
  "API", "P3"),
 ("Settings & tools", "Data Warehouse Builder",
  "Generates and runs scripts that copy data from source tables into a warehouse model.",
  "Working", "No", "-", 9,
  "Script generation, execution (it runs SQL - needs care), table groups, mapping, history. Browser page check found HTTP 500 for a user with no data (marked as known issue).",
  "Snapshot tests of generated SQL for demo schemas; execution test against the CI Postgres; check only admins can execute.",
  "Integration + Security", "P2"),
 ("Settings & tools", "Security basics",
  "Rate limiting, blocking requests to internal addresses, encrypting stored secrets.",
  "Partly built", "No", "-", 17,
  "DB passwords stored in plain text; SSRF guard untested; rate limits untested; debug prints can log keys and answers.",
  "Fix password encryption; unit-test network_guard and crypto; one test per rate-limited endpoint; run 'pip-audit' and 'bandit' in CI.",
  "Security", "P1"),

 # 8 Placeholders
 ("Not built yet (placeholders)", "Analytics dashboard, insights, reports",
  "API endpoints exist but only return placeholder data (TODO).",
  "Placeholder", "No", "-", None,
  "Nothing real to test.",
  "Hide from users or build; add tests when built.",
  "-", "P3"),
 ("Not built yet (placeholders)", "Activity history & usage stats",
  "Placeholder endpoints (TODO).",
  "Placeholder", "No", "-", None, "Nothing real to test.", "Hide or build.", "-", "P3"),
 ("Not built yet (placeholders)", "Workspaces",
  "Placeholder endpoints (TODO).",
  "Placeholder", "No", "-", None, "Nothing real to test.", "Hide or build.", "-", "P3"),
 ("Not built yet (placeholders)", "User management (list / edit / deactivate users)",
  "Placeholder endpoints (TODO).",
  "Placeholder", "No", "-", None, "Nothing real to test.", "Hide or build.", "-", "P3"),
 ("Not built yet (placeholders)", "Export to CSV / PDF / JSON / SQL, scheduled exports",
  "Placeholder endpoints (TODO). Only 'download full result to Excel' is real.",
  "Placeholder", "No", "-", None, "Nothing real to test.", "Hide or build.", "-", "P3"),
 ("Not built yet (placeholders)", "Showcase pages",
  "Pages for database brands, audio/video/image/email data, Zapier, GraphQL, webhooks, RPA, Power Automate, roles and permissions are display-only.",
  "UI only", "Yes", "tests/e2e/test_pages_smoke.py (browser: every page opens with no JavaScript or server errors)", 67,
  "-", "Covered.",
  "UI smoke", "P3"),

 # 9 Whole-app
 ("Whole app", "End-to-end user journey in the browser",
  "Log in, upload a spreadsheet, ask a question, see table + chart, like it, download Excel, set an alert.",
  "Working", "Yes", "tests/e2e/ (Playwright, 83 tests: every page, accounts, chat, data sharing, alerts)", None,
  "Runs with a fake AI on SQLite: does not exercise PostgreSQL, Qdrant or a real model. Not yet covered in the browser: database connections, document upload, API connectors, Settings, LLM Mapping.",
  "Add journeys for the screens listed; a nightly run against the full docker-compose stack with a cheap model.",
  "UI end-to-end", "P2"),
]

# Line coverage after adding the browser tests (pytest-cov, unit + e2e, 22 Dec 2026).
COV_NOW = {
    "Sign up + email verification": 76, "Log in / log out (JWT token)": 76, "Approve / reject employees": 76,
    "Resource Mapping (sharing)": 54, "Data Sources page (Knowledge Base)": 44,
    "Chat history (sidebar)": 63, "Like / Dislike with remarks": 63, "Suggested questions": 63,
    "Query Logs page": 67, "LLM Calls page": 80, "Configure AI models": 44,
    "Live 'Chain of Thought' steps": 94, "Data Warehouse Builder": 32,
    "Query Instructions": 52, "RAG / document search settings": 52, "Showcase pages": 100,
}
FEATURES = [f[:6] + (COV_NOW.get(f[1], f[6]),) + f[7:] for f in FEATURES]

# ---------------------------------------------------------------- tests
TESTS_E2E = [
 ("e2e/test_pages_smoke.py", "All pages (browser)", 64, 0, 2, "Every page opens with no JavaScript errors or HTTP 500; login page; signed-out redirect. 2 known issues: Warehouse page HTTP 500, missing login logo."),
 ("e2e/test_account_journeys.py", "Sign up / log in (browser)", 6, 0, 0, "Sign in, wrong password, sign out, sign up + email link, company approval, other company cannot see request."),
 ("e2e/test_chat_journeys.py", "Chat (browser)", 8, 0, 0, "Model picker, answer + chart + Excel download, KPI + SQL, like, dislike with remarks, Recents, Query Logs."),
 ("e2e/test_data_journeys.py", "Spreadsheets & sharing (browser)", 2, 0, 0, "Upload + preview; admin shares with one colleague, nobody else sees it."),
 ("e2e/test_alert_journey.py", "Alerts (browser)", 1, 0, 0, "Create an alert from a new question with a rule."),
 ("eval/test_eval_harness.py", "Question-bank evaluation", 107, 0, 0, "Harness checks (no AI): all 63 bank questions present and complete, committed expected answers match the catalogue, scorer passes correct answers and fails wrong ones, runner writes the report."),
]

TESTS = [
 ("test_alerts_and_subscriptions.py", "Alerts & Subscriptions", 60, 0, "Rule suggestions and checks, schedules, recipients, email content, scheduled runner, API."),
 ("test_auth.py", "Sign up / log in", 2, 2, "Empty TODO stubs. 2 'pass' because they do nothing; 2 error because the fixture logs in an unverified user."),
 ("test_chart_readability_and_export.py", "Charts, Excel download", 24, 0, "Top-5 bars, one colour, titles, label truncation, no misleading pie; full-result Excel export and 7-day clean-up."),
 ("test_chat_no_subscribe.py", "Chat page layout", 3, 0, "No Subscribe button in chat."),
 ("test_chat_session_resources.py", "Chat attachments", 8, 0, "Files attached to one chat stay private to that chat; deleting the chat deletes them."),
 ("test_feedback_match_threshold.py", "Self-learning", 22, 0, "Likes/dislikes only count at 80%+ similarity (or user's threshold)."),
 ("test_llm_output_guards.py", "Local model output clean-up", 34, 0, "Strips chatty text and invented SQL from model replies."),
 ("test_model_pipeline_sync.py", "Model picker", 5, 0, "Chat bar and Settings > Model Selection stay in sync."),
 ("test_model_selection_priority.py", "Model picker", 6, 0, "The model chosen in chat is the one the SQL pipeline runs."),
 ("test_multi_synthesis_chart.py", "Combine sources", 4, 0, "Chart is built for multi-source answers."),
 ("test_ollama_model_check.py", "Configure models", 6, 0, "Ollama model ids are valid."),
 ("test_query_placeholders.py", "Placeholders", 27, 0, "':as_of' and other placeholders in questions."),
 ("test_query_sense_hint.py", "Database answers", 9, 0, "Question understanding uses router's table hint, feedback, custom instructions."),
 ("test_query_sense_joins.py", "Database answers", 10, 0, "Plan keeps joins, totals, grouping."),
 ("test_query_sense_local_model.py", "Database answers", 10, 0, "Pipeline works on small local Ollama models."),
 ("test_rag_config.py", "RAG settings", 2, 0, "Config file defaults load."),
 ("test_result_combiner.py", "Combine sources", 10, 0, "Joins tables by shared values, computes figures in code."),
 ("test_reusable_query.py", "Self-learning", 7, 0, "Replays a liked SQL / spreadsheet plan with no AI call."),
 ("test_router_llm.py", "Smart router", 7, 0, "Router uses the selected model and the right key."),
 ("test_router_query_guards.py", "Smart router", 2, 0, "Placeholder filling; split DB calls merged."),
 ("test_router_result_combiner.py", "Combine sources", 2, 0, "Router DB + spreadsheet path end-to-end with fake AI."),
 ("test_router_strategy.py", "Smart router", 7, 0, "Router picks specific tables/tools, builds DB strategy."),
 ("test_router_tool_merge.py", "Smart router", 7, 0, "Merges router calls to the same source."),
 ("test_single_figure_and_counting.py", "Database answers", 21, 0, "Distinct counting, category words, single figures stated plainly."),
 ("test_spreadsheet_header_detection.py", "Spreadsheet upload", 12, 0, "Finds the real header row."),
 ("test_spreadsheet_metadata.py", "Spreadsheet upload", 11, 0, "Keeps headers, units and numbers; fills table metadata."),
 ("test_step_model_credentials.py", "LLM Mapping", 8, 0, "Each pipeline step gets its own model's API key."),
]

# ---------------------------------------------------------------- issues
ISSUES = [
 ("API answers never work", "router_service.py:1492 passes feedback_context and hint_tool_name to ask_dynamic_model_with_tools() (api_services.py:91), which accepts neither -> TypeError on every API-track question.", "High", "Verified in code", "No", "Add both parameters to the function; add the API-track test in the Features sheet."),
 ("Database passwords stored in plain text", "database_routes.py create/update save the password as typed; encrypt() is never called.", "High", "Verified in code", "No", "Encrypt on save, decrypt on use; test that the stored value differs from the input."),
 ("Login/sign-up tests are broken stubs", "tests/test_auth.py has 4 TODO tests; 2 error because login now needs a verified email.", "Medium", "Verified by running", "-", "Rewrite as in Features row 'Sign up + email verification'."),
 ("Tests fail on pandas 3", "With pandas 3.x, 5 tests fail (percent text like '0.65%' is no longer read as a number). requirements.txt pins pandas 2.3.2, so the pinned setup is fine.", "Medium", "Verified by running", "Yes", "Keep the pin, run CI on Python 3.11 (as the Dockerfile does), and fix before upgrading pandas."),
 ("No test run on each change", "No CI workflow runs the tests on pull requests.", "Medium", "Verified (no .github/workflows)", "-", "Add a GitHub Actions workflow: Python 3.11, pip install -r requirements.txt, pytest --cov."),
 ("Follow-up questions have no memory", "chat_routes.send_message never passes chat history to the router.", "Medium", "Verified in code", "No", "Product decision; then add a 2-turn router test."),
 ("Only PostgreSQL databases are queryable", "MySQL/Oracle/etc. can be saved but are never read or queried; the user is not told.", "Medium", "Verified in code", "No", "Show 'not supported yet' or add drivers."),
 ("Feedback can be saved as user 1", "_resolve_feedback_user() falls back to user id 1 when the login token can't be read.", "Medium", "Verified in code", "No", "Refuse instead; add API test."),
 ("AI budgets never count spend", "No caller passes model_configuration_id to the LLM call logger.", "Medium", "Verified in code", "No", "Pass it from each tracked call; add budget test."),
 ("Unused code at 0% coverage", "router_services.py, updated_router_services.py, database_services.py are imported nowhere (~560 lines).", "Low", "Verified (no imports)", "-", "Delete them; lowers noise and raises the coverage figure."),
 ("Live steps lost with several workers", "stream_manager keeps steps in one process's memory.", "Medium", "From design document", "No", "Move to Redis pub/sub; test with 2 workers."),
 ("Details popup is slow", "Opening Details re-reads every database live (COUNT(*) and profiling).", "Low", "From design document", "No", "Use cached metadata; add a test that no live connection is made."),
 ("Warehouse Builder page errors for new users", "GET /api/warehouse/tables returns HTTP 500 ('Metamind table metadata not found for this user') for a user with no data sources, instead of an empty list.", "Low", "Verified by browser test", "Yes (known issue in test_pages_smoke.py)", "Return an empty list; the browser test then reports XPASS - remove its mark."),
 ("Broken logo on the login page", "saarthi_login.html uses <img src=\"saarthi-logo.png\">; the app has no such file (404).", "Low", "Verified by browser test", "Yes (known issue in test_pages_smoke.py)", "Add the image under app/static and point the tag at it."),
 ("Saved model API keys are sent to the browser", "GET /api/model-config/configurations returns each model's full settings, including custom_key, and the chat page keeps them in window.modelConfigMap.", "Medium", "Verified in code", "No", "Never return custom_key (send a 'key saved' flag instead); the server already looks the key up when a message is sent. Add an API test that the response has no key."),
 ("Debug prints may log secrets", "get_smart_response and chat_routes print inputs and full answers to stdout.", "Medium", "Partly verified (chat_routes.py prints full answer)", "No", "Replace print() with logging and redaction."),
]

# ---------------------------------------------------------------- plan
PLAN = [
 ("0. Foundation", "1-2 days", "Make tests trustworthy and automatic",
  "Rewrite test_auth.py (its 2 errors make CI red); GitHub Actions workflow added in .github/workflows/tests.yml - add a coverage floor; delete the 3 unused files; add a tests/fixtures folder.",
  "Every pull request shows pass/fail and coverage."),
 ("1. Security & access", "3-4 days", "Nobody sees another person's or company's data",
  "Tests for sign-up, login, approvals, Resource Mapping visibility, chat-history privacy, export download privacy, feedback user, SSRF guard, encryption. Fix plain-text DB passwords.",
  "All P1 security rows show 'Yes'."),
 ("2. Answer engines", "4-6 days", "Each way of answering is tested on its own",
  "Spreadsheet plan executor (pure unit), fix + test API track, document search with in-memory Qdrant, full SQL pipeline with recorded AI replies against a CI Postgres loaded with demo_lending.",
  "router_service, spreadsheet_query_service, llm_service, sql_generator above 60% line coverage."),
 ("3. Setup flows", "3-4 days", "Connecting data works every time",
  "Database add/test/edit/delete/Process, document upload/Process/delete, API connector save/test/delete, Data Sources page, Query Logs, LLM Calls, Warehouse Builder generation.",
  "All 'Connect data' rows 'Yes' or 'Partly' with gaps listed."),
 ("4. Answer quality (question banks) - harness built", "1 day to set up Saarthi, then nightly", "Know how often Saarthi answers the 63 bank questions correctly",
  "DONE (tests/eval): all 63 questions catalogued with fixed :as_of and real placeholder values; reference SQL for every database part, run on the seeded demo data (identical on reload) and committed; facts from the policy .docx and card .xlsx; should-refuse questions from each bank's 'cannot answer' list; scorer for sources, numbers, names, facts and refusals; runner that asks /api/chat/message and writes report.md. "
  "NEXT: 1) connect the demo databases, cards and policies to one Saarthi account; 2) run with each real model and save the report; 3) fix the API track and capture the 2 missing API responses (Lending F2, Manufacturing F1); 4) run nightly with --fail-under.",
  "Every row on the Question Bank sheet has 'Answer tested?' filled from the latest run, with pass rate per model and category."),
 ("5. Browser end-to-end (started)", "2 more days", "The real screens work",
  "DONE (tests/e2e, 83 tests): every page loads; sign in/up/out, email link, approval; ask, chart, Excel download, like/dislike, Recents, Query Logs; spreadsheet upload + sharing; alert creation. NEXT: database connections, document upload, API connectors, Settings, LLM Mapping screens; nightly run on the full docker-compose stack.",
  "Journeys run on every pull request (.github/workflows/tests.yml)."),
 ("6. Load & operations", "2 days", "Works with real traffic",
  "Two gunicorn workers (live steps), scheduler service with a test SMTP catcher, 20 users asking at once, large spreadsheet and PDF uploads.",
  "Known limits written down."),
]

wb = Workbook()

def header(ws, row, cols, widths):
    for i, (c, w) in enumerate(zip(cols, widths), 1):
        cell = ws.cell(row=row, column=i, value=c)
        cell.font = HDR_FONT; cell.fill = HDR_FILL; cell.alignment = Alignment(wrap_text=True, vertical="center"); cell.border = BORDER
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=row + 1, column=3)

def body(ws, r, values, wrap=True):
    for i, v in enumerate(values, 1):
        c = ws.cell(row=r, column=i, value=v)
        c.font = BODY; c.alignment = WRAP; c.border = BORDER

# ---------------- Summary (filled later) ----------------
ws0 = wb.active; ws0.title = "Summary"

# ---------------- Features ----------------
ws = wb.create_sheet("Features & Testing")
cols = ["ID", "Area", "Feature", "What it does (simple words)", "Build status", "Tested?", "Existing tests",
        "Line coverage of main code", "What is NOT tested / gaps", "How to cover it", "Test type", "Priority"]
header(ws, 1, cols, [7, 18, 28, 55, 13, 10, 34, 12, 50, 60, 15, 9])
for n, f in enumerate(FEATURES, 1):
    r = n + 1
    area, feat, simple, status, tested, tests, cov, gap, how, ttype, pri = f
    body(ws, r, [f"F{n:02d}", area, feat, simple, status, tested, tests,
                 (cov / 100) if cov is not None else "n/a", gap, how, ttype, pri])
    ws.cell(row=r, column=3).font = BOLD
    c = ws.cell(row=r, column=8)
    if cov is not None:
        c.number_format = "0%"
    c.alignment = Alignment(horizontal="center", vertical="top")
    for col in (5, 6, 11, 12):
        ws.cell(row=r, column=col).alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
last = len(FEATURES) + 1
ws.auto_filter.ref = f"A1:L{last}"
rng = f"F2:F{last}"
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Yes"'], fill=GREEN))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Partly"'], fill=AMBER))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"No"'], fill=RED))
rng = f"E2:E{last}"
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Broken"'], fill=RED))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Partly built"'], fill=AMBER))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Not built"'], fill=AMBER))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"Placeholder"'], fill=GREY))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"UI only"'], fill=GREY))
rng = f"L2:L{last}"
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"P1"'], fill=RED))
ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=['"P2"'], fill=AMBER))
dv = DataValidation(type="list", formula1='"Yes,Partly,No"', allow_blank=False)
ws.add_data_validation(dv); dv.add(f"F2:F{last}")
dv2 = DataValidation(type="list", formula1='"Working,Partly built,Not built,Broken,Placeholder,UI only"')
ws.add_data_validation(dv2); dv2.add(f"E2:E{last}")

# ---------------- Test inventory ----------------
wt = wb.create_sheet("Existing Tests")
header(wt, 1, ["Test file", "Feature area", "Passed", "Errors / failed", "Known issue (xfail)", "Total", "What it checks"], [40, 30, 10, 14, 12, 10, 80])
ALL_TESTS = [(f, a, p, e, 0, w) for f, a, p, e, w in TESTS] + TESTS_E2E
for n, t in enumerate(ALL_TESTS, 2):
    f_, area, p, e, x, what = t
    body(wt, n, [f_, area, p, e, x, f"=C{n}+D{n}+E{n}", what])
tl = len(ALL_TESTS) + 1
r = tl + 1
body(wt, r, ["TOTAL", "", f"=SUM(C2:C{tl})", f"=SUM(D2:D{tl})", f"=SUM(E2:E{tl})", f"=SUM(F2:F{tl})",
             "Run on 22 Dec 2026, Python 3.13 with the pinned requirements (pandas 2.3.2). With pandas 3.x, 5 more unit tests fail. Browser tests: Playwright 1.63 + Chromium."])
for c in range(1, 8):
    wt.cell(row=r, column=c).font = BOLD
wt.conditional_formatting.add(f"D2:D{tl}", CellIsRule(operator="greaterThan", formula=["0"], fill=RED))
wt.freeze_panes = "B2"

# ---------------- Issues ----------------
wi = wb.create_sheet("Bugs & Risks Found")
header(wi, 1, ["#", "Problem (simple words)", "Detail", "Severity", "How we know", "Caught by a test today?", "Fix + test"], [5, 32, 60, 10, 22, 14, 55])
for n, i in enumerate(ISSUES, 2):
    body(wi, n, [n - 1, *i])
    wi.cell(row=n, column=2).font = BOLD
il = len(ISSUES) + 1
wi.conditional_formatting.add(f"D2:D{il}", CellIsRule(operator="equal", formula=['"High"'], fill=RED))
wi.conditional_formatting.add(f"D2:D{il}", CellIsRule(operator="equal", formula=['"Medium"'], fill=AMBER))
wi.freeze_panes = "C2"

# ---------------- Question bank ----------------
import qbank
QROWS = (qbank.bank_rows(DOCS) + qbank.API
         + qbank.refusal_rows() + qbank.loanq_rows(DOCS / "LoanQestions.txt"))
wq = wb.create_sheet("Question Bank")
header(wq, 1, ["Source", "ID", "Category", "Question", "Data sources needed", "Expected logic / answer",
               "Saarthi track(s)", "Answer tested?", "Related existing test", "Notes and blockers", "How to test it"],
       [20, 6, 20, 55, 28, 55, 20, 10, 34, 50, 50])
for n, row in enumerate(QROWS, 2):
    body(wq, n, row)
    wq.cell(row=n, column=4).font = BOLD
    for col in (2, 8):
        wq.cell(row=n, column=col).alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
ql = len(QROWS) + 1
wq.auto_filter.ref = f"A1:K{ql}"
wq.conditional_formatting.add(f"H2:H{ql}", CellIsRule(operator="equal", formula=['"Yes"'], fill=GREEN))
wq.conditional_formatting.add(f"H2:H{ql}", CellIsRule(operator="equal", formula=['"Partly"'], fill=AMBER))
wq.conditional_formatting.add(f"H2:H{ql}", CellIsRule(operator="equal", formula=['"No"'], fill=RED))
dvq = DataValidation(type="list", formula1='"Yes,Partly,No"')
wq.add_data_validation(dvq); dvq.add(f"H2:H{ql}")

# ---------------- Test cases ----------------
import testcases, qcases
FEAT_NAME = {f"F{i:02d}": f[1] for i, f in enumerate(FEATURES, 1)}
TC_ROWS, _seq = [], {}
for fid, scen, steps, exp, typ, pri, auto, existing, status in testcases.CASES:
    _seq[fid] = _seq.get(fid, 0) + 1
    TC_ROWS.append([f"TC-{fid}-{_seq[fid]:02d}", fid, FEAT_NAME[fid], scen, steps, exp, typ, pri, auto, existing, status])
for qid, fid, src, q, steps, exp, typ, pri, auto, existing, status in qcases.question_cases():
    TC_ROWS.append([f"TC-{qid}", fid, FEAT_NAME[fid] + " - " + src, q, steps, exp, typ, pri, auto, existing, status])
wt = wb.create_sheet("Test Cases")
header(wt, 1, ["Test case", "Feature", "Feature name / source", "Scenario / question", "Steps", "Expected result",
               "Type", "Priority", "Automated?", "Existing test / where", "Status"],
       [17, 8, 30, 50, 45, 60, 10, 8, 10, 42, 22])
for n, row in enumerate(TC_ROWS, 2):
    body(wt, n, row)
    wt.cell(row=n, column=1).font = BOLD
    for col in (2, 7, 8, 9):
        wt.cell(row=n, column=col).alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
tcl = len(TC_ROWS) + 1
wt.auto_filter.ref = f"A1:K{tcl}"
wt.freeze_panes = "B2"
for word, fill in (("Yes", GREEN), ("Partly", AMBER), ("No", RED)):
    wt.conditional_formatting.add(f"I2:I{tcl}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))
for word, fill in (("Passing", GREEN), ("Known bug", RED), ("Blocked by bug", RED), ("Not automated", AMBER), ("Ready - not yet run", AMBER)):
    wt.conditional_formatting.add(f"K2:K{tcl}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))
dvt = DataValidation(type="list", formula1='"Yes,Partly,No"')
wt.add_data_validation(dvt); dvt.add(f"I2:I{tcl}")
dvs = DataValidation(type="list", formula1='"Passing,Known bug,Not automated,Blocked by bug,Not built,Ready - not yet run,Skipped - no expected answer"')
wt.add_data_validation(dvs); dvs.add(f"K2:K{tcl}")

# ---------------- Plan ----------------
wp = wb.create_sheet("Coverage Plan")
header(wp, 1, ["Phase", "Effort (1 engineer)", "Goal", "What to do", "Done when"], [24, 16, 32, 85, 45])
for n, p in enumerate(PLAN, 2):
    body(wp, n, list(p))
    wp.cell(row=n, column=1).font = BOLD
r = len(PLAN) + 3
wp.cell(row=r, column=1, value="Tools to use").font = BOLD
tools = [
 ("pytest + Flask test client + in-memory SQLite", "API tests without any server (pattern already used in test_alerts_and_subscriptions.py)."),
 ("Fake LLM (unittest.mock)", "Returns fixed replies so AI steps are tested quickly, free and repeatably."),
 ("GitHub Actions 'services: postgres' / docker-compose", "Real PostgreSQL loaded with demo_lending and demo_manufacturing data for SQL tests."),
 ("qdrant_client ':memory:' + fake embeddings", "Document search tests with no Qdrant server or model download."),
 ("'responses' library", "Fakes outside REST APIs for API-connector tests."),
 ("Playwright (pre-installed)", "Browser end-to-end journeys and screenshot checks."),
 ("pytest-cov", "Line coverage report on each run; current total 47%."),
 ("bandit, pip-audit", "Security scan of code and dependencies."),
 ("Question-bank evaluation (tests/eval)", "Built. Asks Saarthi the 63 bank questions and scores each against reference answers; needs a real model."),
]
for k, (t, why) in enumerate(tools, r + 1):
    wp.cell(row=k, column=1, value=t).font = BODY
    wp.cell(row=k, column=3, value=why).font = BODY
    wp.merge_cells(start_row=k, start_column=3, end_row=k, end_column=4)
    wp.cell(row=k, column=1).alignment = WRAP
    wp.cell(row=k, column=3).alignment = WRAP

# ---------------- Summary ----------------
ws0.column_dimensions["A"].width = 44
for col in "BCDE":
    ws0.column_dimensions[col].width = 14
ws0["A1"] = "Saarthi 2.0 - Features & Test Coverage"; ws0["A1"].font = Font(name=F, size=14, bold=True)
ws0["A2"] = "Snapshot of main at commit 4d4c0bb plus the browser tests in tests/e2e, 22 Dec 2026. Counts below are formulas over the other sheets."
ws0["A2"].font = Font(name=F, size=9, italic=True)
FS = "'Features & Testing'"
rows = [
 ("FEATURES", None),
 ("Total features listed", f"=COUNTA({FS}!A2:A{last})"),
 ("Tested (Yes)", f'=COUNTIF({FS}!F2:F{last},"Yes")'),
 ("Partly tested", f'=COUNTIF({FS}!F2:F{last},"Partly")'),
 ("Not tested", f'=COUNTIF({FS}!F2:F{last},"No")'),
 ("Share fully tested", "=IFERROR(B6/B5,0)"),
 ("", None),
 ("BUILD STATUS", None),
 ("Working", f'=COUNTIF({FS}!E2:E{last},"Working")'),
 ("Partly built / Not built", f'=COUNTIF({FS}!E2:E{last},"Partly built")+COUNTIF({FS}!E2:E{last},"Not built")'),
 ("Broken", f'=COUNTIF({FS}!E2:E{last},"Broken")'),
 ("Placeholder / UI only", f'=COUNTIF({FS}!E2:E{last},"Placeholder")+COUNTIF({FS}!E2:E{last},"UI only")'),
 ("", None),
 ("PRIORITY OF TESTING GAPS (not fully tested)", None),
 ("P1 - do first", f'=COUNTIFS({FS}!L2:L{last},"P1",{FS}!F2:F{last},"<>Yes")'),
 ("P2", f'=COUNTIFS({FS}!L2:L{last},"P2",{FS}!F2:F{last},"<>Yes")'),
 ("P3", f'=COUNTIFS({FS}!L2:L{last},"P3",{FS}!F2:F{last},"<>Yes")'),
 ("", None),
 ("AUTOMATED TESTS TODAY", None),
 ("Test files", f"=COUNTA('Existing Tests'!A2:A{tl})"),
 ("Tests passing", f"='Existing Tests'!C{tl+1}"),
 ("Tests erroring / failing", f"='Existing Tests'!D{tl+1}"),
 ("Known issues found by tests (xfail)", f"='Existing Tests'!E{tl+1}"),
 ("Line coverage of app/ code, unit + browser tests (pytest-cov)", 0.53),
 ("High-severity bugs found", "=COUNTIF('Bugs & Risks Found'!D2:D%d,\"High\")" % il),
 ("", None),
 ("TEST CASES (Test Cases sheet)", None),
 ("Test cases written", f"=COUNTA('Test Cases'!A2:A{tcl})"),
 ("  for features (TC-F..)", f"=COUNTIF('Test Cases'!A2:A{tcl},\"TC-F*\")"),
 ("  for bank questions", f"=COUNTA('Test Cases'!A2:A{tcl})-COUNTIF('Test Cases'!A2:A{tcl},\"TC-F*\")"),
 ("Automated and passing", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Passing\")"),
 ("Would fail today because of a known bug", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Known bug\")"),
 ("Question cases ready, need a real-model run", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Ready - not yet run\")"),
 ("Blocked by a bug", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Blocked by bug\")"),
 ("Written, not automated yet", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Not automated\")"),
 ("Feature not built yet / no expected answer", f"=COUNTIF('Test Cases'!K2:K{tcl},\"Not built\")+COUNTIF('Test Cases'!K2:K{tcl},\"Skipped*\")"),
 ("", None),
 ("QUESTION BANKS (docs/)", None),
 ("Questions listed", f"=COUNTA('Question Bank'!B2:B{ql})"),
 ("Reference answer ready in tests/eval", f"=COUNTIF('Question Bank'!K2:K{ql},\"Ready*\")"),
 ("Answer checked against a real model", f"=COUNTIF('Question Bank'!H2:H{ql},\"Yes\")"),
 ("Not checked", f"=COUNTIF('Question Bank'!H2:H{ql},\"No\")"),
 ("API questions blocked by the API-track bug", f"=COUNTIF('Question Bank'!C2:C{ql},\"6 External APIs\")"),
 ("Refusal checks (should say data is missing)", f"=COUNTIF('Question Bank'!C2:C{ql},\"7 Should refuse\")"),
]
for i, (label, val) in enumerate(rows, 4):
    a = ws0.cell(row=i, column=1, value=label)
    if val is None:
        a.font = Font(name=F, size=10, bold=True, color="1F3864")
        continue
    a.font = BODY
    b = ws0.cell(row=i, column=2, value=val); b.font = BOLD
    b.alignment = Alignment(horizontal="right")
    if label.startswith("Share") or label.startswith("Line coverage"):
        b.number_format = "0%"
ws0.cell(row=27, column=3, value="Measured value, not a formula (pytest-cov run, 22 Dec 2026; 47% with unit tests only)").font = Font(name=F, size=9, italic=True)
r = len(rows) + 6
ws0.cell(row=r, column=1, value="How to read this workbook").font = BOLD
notes = [
 "Features & Testing - every feature in simple words, whether it is tested, what is missing and how to cover it. Filter by Tested? or Priority.",
 "Existing Tests - the 27 unit test files, 5 browser test files and the question-bank harness checks, and what each one checks.",
 "Bugs & Risks Found - problems seen while reviewing; 'Verified' means checked in the code or by running it.",
 "Question Bank - every question in the Lending and Manufacturing banks and LoanQestions.txt: what it needs, whether its answer is tested, blockers, and how to test it.",
 "Test Cases - every test case for every feature and every bank question: steps, expected result, whether it is automated and its status. Filter by Status or Priority.",
 "Coverage Plan - phased plan and tools to close the gaps.",
 "Tested? = Yes: main behaviour has automated tests. Partly: some paths tested. No: no automated test.",
 "Line coverage = % of lines in that feature's main file(s) run by the unit and browser tests together. 'n/a' = not measured separately.",
 "Browser tests (tests/e2e) use a fake AI on SQLite: they check screens and flows, not answer quality. See tests/e2e/README.md.",
 "Tested? and Build status are drop-downs: update them as tests are added and the Summary recounts.",
]
for k, n_ in enumerate(notes, r + 1):
    c = ws0.cell(row=k, column=1, value=n_); c.font = BODY
    ws0.merge_cells(start_row=k, start_column=1, end_row=k, end_column=5)
    c.alignment = Alignment(wrap_text=True, vertical="top")
    ws0.row_dimensions[k].height = 28

wb.save(OUT)
print("saved", OUT, "features", len(FEATURES))
