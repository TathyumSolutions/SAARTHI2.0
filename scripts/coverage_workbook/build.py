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
from openpyxl.formatting.rule import CellIsRule, FormulaRule
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                      # repository root
sys.path[:0] = [str(HERE), str(ROOT)]
import cycle  # noqa: E402  ('Run in this cycle' column)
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
  "Working", "Yes", "tests/test_auth.py (sign-up, bad forms, duplicate email, verification link works once, wrong token); tests/e2e/test_account_journeys.py (browser: sign up, verify from the email link, sign in)", 38,
  "Expired token, resend verification. No password strength rule exists, so a weak password is accepted.",
  "Add expired-token and resend-verification tests to test_auth.py; decide on a password rule.",
  "API", "P1"),
 ("Accounts & access", "Log in / log out (JWT token)",
  "Email + password gives a 1-hour login token. Blocked when the email is not verified or the account is pending/rejected. Every login is written to the audit log.",
  "Working", "Yes", "tests/test_auth.py (login, wrong password, unknown user, unverified, last_login, profile, logout, token needed); tests/e2e/test_account_journeys.py (browser: sign in, wrong password, unverified, pending, sign out); test_pages_smoke.py (signed-out user sent to login)", 38,
  "Rejected account, audit row, token expiry, rate limit on login.",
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
  "Create, test, edit, delete; only creator or company admin may edit/delete; delete removes sharing rows; password is stored encrypted when ENCRYPTION_KEY is set.",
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
  "Working", "Partly", "-", 9,
  "The TypeError is fixed (ask_dynamic_model_with_tools() now takes feedback_context and hint_tool_name). The MCP tool path is tested; a registered REST API answering a question is not.",
  "Test: fake LLM returns a tool call, 'responses' fakes the API, assert the answer contains the API data.",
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
  "Working", "Yes", "tests/test_conversation_context.py (13: follow-up rewritten from the chat's recent turns, fallbacks, history per chat and per user, capped, deleted with the chat, Gateway sessions)", None,
  "How well a real model rewrites follow-ups; a follow-up in the browser.",
  "Add 2-turn questions to tests/eval; a browser test that asks a follow-up.",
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
 ("Ask questions", "Saarthi Gateway: REST API (/api/v1) + MCP server, API keys",
  "Other systems and AI assistants can ask Saarthi questions over HTTP or MCP, with API keys made under Settings > Saarthi Gateway (old API Mode page now forwards there).",
  "Working", "Yes", "tests/test_gateway.py (keys shown once and stored hashed; revoked / expired / wrong scope refused; REST chat; results private; MCP server tools act as the key's owner)", None,
  "Rate limits; MCP with a real outside client.",
  "Rate-limit test on /api/v1/chat; manual check with an MCP client.",
  "API", "P2"),

 # 4 Self-learning
 ("Self-learning", "Like / Dislike with remarks",
  "Thumbs up or down on an answer, with an optional comment.",
  "Working", "Partly", "test_feedback_match_threshold.py (matching logic); tests/e2e/test_chat_journeys.py (browser: like and dislike-with-remarks saved against the query and user)", 34,
  "Feedback and chat lists refuse a token whose user no longer exists (was: acted as user 1).",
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
  "Working", "Yes", "test_alerts_and_subscriptions.py, test_chat_no_subscribe.py, test_email_delivery_and_schedules.py (real SMTP delivery to a local test server, clock changes); tests/e2e/test_alert_journey.py, tests/e2e/test_subscription_and_theme.py (browser: create an alert and a weekly subscription)", 78,
  "The docker scheduler service running jobs at the right time.",
  "Start docker compose with the scheduler; check one job runs once.",
  "Integration", "P3"),
 ("Reports & monitoring", "Email sending",
  "Sends verification emails and alert/subscription emails.",
  "Working", "Yes", "test_email_delivery_and_schedules.py (real SMTP to a local test server; mail server down); mocked inside test_alerts_and_subscriptions.py", 17,
  "TLS / SSL login against a real provider.",
  "Manual check with the company's SMTP settings.",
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
  "Working", "Partly", "tests/e2e/test_pages_smoke.py (page opens for a user with no data sources)", 9,
  "Script generation, execution (it runs SQL - needs care), table groups, mapping, history.",
  "Snapshot tests of generated SQL for demo schemas; execution test against the CI Postgres; check only admins can execute.",
  "Integration + Security", "P2"),
 ("Settings & tools", "Security basics",
  "Rate limiting, blocking requests to internal addresses, encrypting stored secrets.",
  "Partly built", "No", "-", 17,
  "SSRF guard untested; rate limits untested; debug prints can log keys and answers.",
  "Unit-test network_guard; one test per rate-limited endpoint; run 'pip-audit' and 'bandit' in CI.",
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

 # 10 Added later (Governance, Gateway, files) - kept at the end so F01-F55 keep their numbers
 ("Governance", "Guardrails (PII masking, fact check, policies)",
  "Checks every question and answer: masks personal data before it reaches an outside AI, checks numbers in the answer against the data, applies the company's policy; cloud guardrail providers can be plugged in.",
  "Working", "Yes", "tests/test_guardrails_detectors.py, tests/test_guardrails_pipeline.py, tests/test_guardrails_providers.py (69 tests, fake AI and mocked HTTP)", None,
  "Real cloud provider calls; Governance pages in the browser.",
  "Browser journey: turn a guardrail on, ask a question that trips it, see the event listed.",
  "Unit + API", "P1"),
 ("Governance", "Security Guardrails (secrets, banned words, hidden characters, token limits, bias)",
  "Extra checks that stop secrets, banned words, hidden characters and over-long prompts, and count tokens used per stage.",
  "Working", "Yes", "tests/test_security_guardrails.py (19)", None,
  "The Security Guardrails page in the browser.",
  "Browser journey for the guardrail cards.",
  "Unit + API", "P1"),
 ("Governance", "Evaluators (score answers, datasets, suites, CI runs)",
  "Admins define rules that score Saarthi's answers, group test questions into datasets and suites, run them, compare runs, and run them from CI with a token.",
  "Working", "Yes", "tests/test_evaluators.py (20)", None,
  "A run with a real model; the Evaluators pages in the browser.",
  "Run a suite with the demo data and a real model; browser journey.",
  "Unit + API", "P2"),
 ("Connect data", "MCP connectors (use tools of outside MCP servers)",
  "Admins add outside MCP servers; Saarthi lists their tools, lets admins choose which to allow, and the router can call them.",
  "Working", "Partly", "tests/test_gateway.py (connector save and sync, disabled tools refused, internal URLs blocked, router calls an MCP tool)", None,
  "A real outside MCP server; the connectors page in the browser.",
  "Test against a small local MCP server; browser journey.",
  "API", "P2"),
 ("Connect data", "ZIP and SharePoint import, type detection",
  "On the Files page a ZIP or SharePoint folder can be imported; each file's real type is detected and sent to the document or spreadsheet engine.",
  "Working", "Partly", "tests/test_files_import_and_processing.py (16), tests/test_ingestion.py (10), tests/test_unstructured_upload.py (3)", None,
  "Real SharePoint sign-in (mocked in tests); large ZIPs.",
  "Manual SharePoint check; size-limit test.",
  "Unit + API", "P2"),
 ("Ask questions", "Interactive visual pane (explore views, filtered export)",
  "Answers open in a pane with several chart and table views, plain-words tab names, and export of the filtered rows.",
  "Working", "Partly", "tests/test_visual_bundle.py (33); tests/e2e/test_chat_journeys.py (chart drawn)", None,
  "Switching views and filtered export in the browser.",
  "Browser journey: open the pane, switch view, export filtered rows.",
  "Unit + Browser", "P2"),
 ("Whole app", "Dark / Light theme",
  "Users switch between a dark and a light look, including the sign-in page.",
  "Working", "Yes", "tests/e2e/test_subscription_and_theme.py (Light kept on every page and the sign-in page)", None,
  "Charts and every page's colours in Light (visual check).",
  "Screenshot comparison of key pages in both themes.",
  "Browser", "P3"),
 ("Whole app", "Safe first start (database set-up)",
  "When the web app and the scheduler start together on an empty database server, they no longer clash while creating databases and tables.",
  "Working", "Yes", "tests/test_db_bootstrap_concurrency.py (3)", None,
  "A real two-container start.",
  "Covered; optional docker compose check.",
  "Integration", "P3"),
]

# Test files that also cover an existing feature (added to its 'tests' column)
MORE_TESTS = {
    "Document upload + 'Process' (PDF, Word, text)": "tests/test_files_import_and_processing.py, tests/test_ingestion.py, tests/test_unstructured_upload.py",
    "Smart router (picks the right source)": "tests/test_general_heuristic.py, tests/test_router_schema_compact.py",
    "Database answers (AI writes SQL)": "tests/test_infer_db_relations.py, tests/test_query_sense_table_relevance.py, tests/test_relative_date_anchor.py",
    "Live 'Chain of Thought' steps": "tests/test_cot_details.py",
    "Charts with answers": "tests/test_chart_period_and_rates.py, tests/test_visual_bundle.py",
    "Works with small local models (Ollama)": "tests/test_ollama_fallback.py (falls back to a cloud model)",
    "API answers (call a registered API)": "tests/test_gateway.py::test_router_api_track_calls_an_mcp_server_tool",
}
FEATURES = [f[:5] + ((f[5] if f[5] != "-" else "") + ("; " if f[5] != "-" else "") + MORE_TESTS[f[1]],) + f[6:]
            if f[1] in MORE_TESTS else f for f in FEATURES]

# Line coverage of each feature's main file (pytest-cov, unit + e2e, 28 Dec 2026).
COV_NOW = {
    "Sign up + email verification": 80, "Log in / log out (JWT token)": 80, "Approve / reject employees": 80,
    "Resource Mapping (sharing)": 54, "Data Sources page (Knowledge Base)": 44,
    "Chat history (sidebar)": 70, "Like / Dislike with remarks": 70, "Suggested questions": 70,
    "Query Logs page": 67, "LLM Calls page": 80, "Configure AI models": 62,
    "Live 'Chain of Thought' steps": 98, "Data Warehouse Builder": 32,
    "Query Instructions": 52, "RAG / document search settings": 52, "Showcase pages": 100,
}
FEATURES = [f[:6] + (COV_NOW.get(f[1], f[6]),) + f[7:] for f in FEATURES]

# ---------------------------------------------------------------- tests
TESTS_E2E = [
 ("e2e/test_pages_smoke.py", "All pages (browser)", 66, 0, 0, "Every page opens with no JavaScript errors or HTTP 500; login page images and Saarthi mark; signed-out redirect; old API Mode URL forwards to Settings."),
 ("e2e/test_account_journeys.py", "Sign up / log in (browser)", 6, 0, 0, "Sign in, wrong password, sign out, sign up + email link, company approval, other company cannot see request."),
 ("e2e/test_chat_journeys.py", "Chat (browser)", 8, 0, 0, "Model picker, answer + chart + Excel download, KPI + SQL, like, dislike with remarks, Recents, Query Logs."),
 ("e2e/test_data_journeys.py", "Spreadsheets & sharing (browser)", 2, 0, 0, "Upload + preview; admin shares with one colleague, nobody else sees it."),
 ("e2e/test_alert_journey.py", "Alerts (browser)", 1, 0, 0, "Create an alert from a new question with a rule."),
 ("e2e/test_subscription_and_theme.py", "Subscriptions, theme (browser)", 2, 0, 0, "Create a weekly subscription (no rule, skip if empty); Light theme kept on every page and the sign-in page."),
 ("llm/test_real_model.py", "AI with a real model", 0, 0, 0, "Router picks DB / spreadsheet / document / general with the model in .env; follow-up rewrite. 5 tests, skipped (C) when no model or key is set."),
 ("eval/test_eval_harness.py", "Question-bank evaluation", 107, 0, 0, "Harness checks (no AI): all 63 bank questions present and complete, committed expected answers match the catalogue, scorer passes correct answers and fails wrong ones, runner writes the report."),
]

TESTS = [
 ("test_alerts_and_subscriptions.py", "Alerts & Subscriptions", 60, 0, "Rule suggestions and checks, schedules, recipients, email content, scheduled runner, API."),
 ("test_auth.py", "Sign up / log in", 12, 0, "Sign-up roles and status, bad forms, duplicate email, verification link once only, login refusals, last_login, profile, logout."),
 ("test_chart_period_and_rates.py", "Charts", 5, 0, "A month number is a time axis, not a measure; rates are averaged, never summed."),
 ("test_chart_readability_and_export.py", "Charts, Excel download", 24, 0, "Top-5 bars, one colour, titles, label truncation, no misleading pie; full-result Excel export and 7-day clean-up."),
 ("test_chat_no_subscribe.py", "Chat page layout", 3, 0, "No Subscribe button in chat."),
 ("test_chat_session_resources.py", "Chat attachments", 8, 0, "Files attached to one chat stay private to that chat; deleting the chat deletes them."),
 ("test_conversation_context.py", "Follow-up questions", 15, 0, "Follow-ups rewritten from the chat's recent turns; fallbacks; history per chat and user, capped, deleted with the chat."),
 ("test_cot_details.py", "Chain of Thought", 5, 0, "Chosen data sources described (type, name, facts, sub-question)."),
 ("test_db_bootstrap_concurrency.py", "Safe first start", 2, 0, "Two processes creating databases and tables at once do not clash (1 more is skipped without PostgreSQL)."),
 ("test_email_delivery_and_schedules.py", "Email, Alerts & Subscriptions", 8, 0, "Subscription email delivered over real SMTP (local test server) with the Excel; mail server down handled; schedules across clock changes."),
 ("test_evaluators.py", "Evaluators", 20, 0, "Scoring rules, sandbox, calibration, compare, datasets, suites, runs, CI token, admin-only."),
 ("test_db_password_encryption.py", "Database connections", 6, 0, "Passwords stored encrypted, never returned, kept on edit; every connect decrypts."),
 ("test_feedback_match_threshold.py", "Self-learning", 22, 0, "Likes/dislikes only count at 80%+ similarity (or user's threshold)."),
 ("test_files_import_and_processing.py", "Files: ZIP / SharePoint import", 22, 0, "Type detection by content, ZIP import, SharePoint import (mocked), Process sends each file to the right engine."),
 ("test_gateway.py", "Saarthi Gateway, MCP connectors", 18, 0, "API keys, REST API, MCP server acting as the key's owner, MCP connectors, internal-URL guard, router calling an MCP tool."),
 ("test_general_heuristic.py", "Smart router", 18, 0, "Greeting / date-time shortcut only for messages that are just that."),
 ("test_guardrails_detectors.py", "Guardrails", 28, 0, "Built-in detectors, numeric fact check, masking, policy validation."),
 ("test_guardrails_pipeline.py", "Guardrails", 36, 0, "Blocking, masking, fact check, write-SQL withheld, outside-AI tokenisation, admin API, audit, events."),
 ("test_guardrails_providers.py", "Guardrails", 14, 0, "Cloud provider adapters (mocked HTTP), engine registry, masking in alert emails."),
 ("test_infer_db_relations.py", "Database answers", 8, 0, "Only real joins between tables are inferred (demo schemas)."),
 ("test_ingestion.py", "Document upload", 10, 0, "Every accepted file type reaches a loader: images, scans, email, old text encodings."),
 ("test_llm_output_guards.py", "Local model output clean-up", 34, 0, "Strips chatty text and invented SQL from model replies."),
 ("test_model_pipeline_sync.py", "Model picker", 11, 0, "Chat bar and Settings > Model Selection stay in sync."),
 ("test_model_key_privacy.py", "Configure AI models", 7, 0, "Saved API keys never in responses or the chat page; edit keeps the key; keys not shared across accounts or companies."),
 ("test_model_selection_priority.py", "Model picker", 9, 0, "The model chosen in chat is the one the SQL pipeline runs."),
 ("test_multi_synthesis_chart.py", "Combine sources", 4, 0, "Chart is built for multi-source answers."),
 ("test_no_user_fallback.py", "Security", 2, 0, "A token for a deleted user is refused, not treated as user 1."),
 ("test_ollama_fallback.py", "Local models", 8, 0, "A failing local (Ollama) model falls back to a cloud model."),
 ("test_ollama_model_check.py", "Configure models", 6, 0, "Ollama model ids are valid."),
 ("test_query_placeholders.py", "Placeholders", 27, 0, "':as_of' and other placeholders in questions."),
 ("test_query_sense_hint.py", "Database answers", 9, 0, "Question understanding uses router's table hint, feedback, custom instructions."),
 ("test_query_sense_joins.py", "Database answers", 10, 0, "Plan keeps joins, totals, grouping."),
 ("test_query_sense_local_model.py", "Database answers", 10, 0, "Pipeline works on small local Ollama models."),
 ("test_query_sense_table_relevance.py", "Database answers", 7, 0, "The tables a local model is shown include the ones the answer needs (bank questions)."),
 ("test_rag_config.py", "RAG settings", 2, 0, "Config file defaults load."),
 ("test_relative_date_anchor.py", "Database answers", 4, 0, "'Last 6 months' counts back from the latest date in the data unless instructions say today."),
 ("test_result_combiner.py", "Combine sources", 10, 0, "Joins tables by shared values, computes figures in code."),
 ("test_reusable_query.py", "Self-learning", 7, 0, "Replays a liked SQL / spreadsheet plan with no AI call."),
 ("test_router_llm.py", "Smart router", 7, 0, "Router uses the selected model and the right key."),
 ("test_router_query_guards.py", "Smart router", 2, 0, "Placeholder filling; split DB calls merged."),
 ("test_router_result_combiner.py", "Combine sources", 2, 0, "Router DB + spreadsheet path end-to-end with fake AI."),
 ("test_router_schema_compact.py", "Smart router", 11, 0, "Compact schema in the router prompt, size budget, balanced data hints."),
 ("test_router_strategy.py", "Smart router", 7, 0, "Router picks specific tables/tools, builds DB strategy."),
 ("test_router_tool_merge.py", "Smart router", 7, 0, "Merges router calls to the same source."),
 ("test_run_cycle.py", "Test-cycle runner", 10, 0, "Only Y rows run; each becomes P / F / C; --select, --also; eval selectors; a part that cannot run makes the case C."),
 ("test_security_guardrails.py", "Security Guardrails", 19, 0, "Secrets, banned words, hidden characters, token limit, bias, guardrail cards, usage metering."),
 ("test_single_figure_and_counting.py", "Database answers", 22, 0, "Distinct counting, category words, single figures stated plainly."),
 ("test_spreadsheet_header_detection.py", "Spreadsheet upload", 12, 0, "Finds the real header row."),
 ("test_spreadsheet_metadata.py", "Spreadsheet upload", 11, 0, "Keeps headers, units and numbers; fills table metadata."),
 ("test_step_model_credentials.py", "LLM Mapping", 8, 0, "Each pipeline step gets its own model's API key."),
 ("test_unstructured_upload.py", "Document upload", 3, 0, "Each upload category accepts only its formats; page lists what the server accepts."),
 ("test_visual_bundle.py", "Visual pane", 37, 0, "View choice and ranking, plain-words tabs, no cell values in the bundle, private rows, filtered export."),
]

# ---------------------------------------------------------------- issues
ISSUES = [
 ("API answers never work", "Was: router passed feedback_context and hint_tool_name to ask_dynamic_model_with_tools(), which accepted neither (TypeError). FIXED on this branch: the function takes both.", "Fixed (28 Dec 2026)", "Verified in code", "Yes (tests/test_gateway.py, MCP tool path)", "Add a test for a registered REST API answering a question."),
 ("Database passwords stored in plain text", "Was: database_routes.py saved the password as typed. FIXED: encrypted on save with ENCRYPTION_KEY (see .env.example), decrypted only where Saarthi connects; old plain rows still work.", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_db_password_encryption.py)", "Set ENCRYPTION_KEY in production, or passwords are still stored as typed."),
 ("Login/sign-up tests are broken stubs", "Was: tests/test_auth.py had 4 TODO tests, 2 erroring. FIXED: rewritten as 12 real tests.", "Fixed (28 Dec 2026)", "Verified by running", "Yes", "-"),
 ("Tests fail on pandas 3", "With pandas 3.x, 5 tests fail (percent text like '0.65%' is no longer read as a number). requirements.txt pins pandas 2.3.2, so the pinned setup is fine.", "Medium", "Verified by running", "Yes", "Keep the pin, run CI on Python 3.11 (as the Dockerfile does), and fix before upgrading pandas."),
 ("No test run on each change", "Was: no CI workflow. FIXED: .github/workflows/tests.yml runs unit and browser tests on pull requests.", "Fixed (28 Dec 2026)", "Verified (workflow file)", "-", "Add a coverage floor."),
 ("Follow-up questions have no memory", "Was: chat history never reached the router. FIXED on this branch: app/services/conversation_context.py rewrites follow-ups from recent turns.", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_conversation_context.py)", "Add 2-turn questions to tests/eval."),
 ("Only PostgreSQL databases are queryable", "MySQL/Oracle/etc. can be saved but are never read or queried; the user is not told.", "Medium", "Verified in code", "No", "Show 'not supported yet' or add drivers."),
 ("Feedback can be saved as user 1", "Was: _resolve_feedback_user() fell back to user id 1 (so a deleted user's token saw user 1's chats). FIXED: refused with HTTP 401.", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_no_user_fallback.py)", "-"),
 ("AI budgets never count spend", "No caller passes model_configuration_id to the LLM call logger.", "Medium", "Verified in code", "No", "Pass it from each tracked call; add budget test."),
 ("Unused code at 0% coverage", "Was: router_services.py, updated_router_services.py, database_services.py were imported nowhere (~560 lines; one printed part of the API key). FIXED: deleted.", "Fixed (28 Dec 2026)", "Verified (no imports)", "-", "-"),
 ("Live steps lost with several workers", "stream_manager keeps steps in one process's memory.", "Medium", "From design document", "No", "Move to Redis pub/sub; test with 2 workers."),
 ("Details popup is slow", "Opening Details re-reads every database live (COUNT(*) and profiling).", "Low", "From design document", "No", "Use cached metadata; add a test that no live connection is made."),
 ("Warehouse Builder page errors for new users", "Was: GET /api/warehouse/tables returned HTTP 500 for a user with no data sources. FIXED: returns an empty list; the page says to add data sources first.", "Fixed (28 Dec 2026)", "Verified by browser test", "Yes (test_pages_smoke.py)", "-"),
 ("Broken logo on the login page", "Was: saarthi_login.html asked for saarthi-logo.png, which the app does not have (404). FIXED: the page shows its built-in Saarthi mark; no missing file is requested.", "Fixed (28 Dec 2026)", "Verified by browser test", "Yes (test_pages_smoke.py)", "To use a real logo image, add it under app/static/images."),
 ("Saved model API keys are sent to the browser", "Was: model configuration responses included custom_key and the chat page kept it. FIXED: responses send has_custom_key only; the server looks the key up (own or same-company configuration only).", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_model_key_privacy.py)", "-"),
 ("Debug prints may log secrets", "get_smart_response and chat_routes print inputs and full answers to stdout.", "Medium", "Partly verified (chat_routes.py prints full answer)", "No", "Replace print() with logging and redaction."),
]

# ---------------------------------------------------------------- plan
PLAN = [
 ("0. Foundation", "1-2 days", "Make tests trustworthy and automatic",
  "DONE: test_auth.py rewritten (12 tests); GitHub Actions workflow in .github/workflows/tests.yml; whole suite passes on Linux and Windows. the 3 unused files deleted. NEXT: add a coverage floor.",
  "Every pull request shows pass/fail and coverage."),
 ("1. Security & access", "3-4 days", "Nobody sees another person's or company's data",
  "Tests for sign-up, login, approvals, Resource Mapping visibility, chat-history privacy, export download privacy, SSRF guard. (Done: sign-up/login, feedback user, DB password encryption, model keys kept off the browser.)",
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
             "Run on 28 Dec 2026, Python 3.13 with the pinned requirements (pandas 2.3.2). With pandas 3.x, 5 more unit tests fail. Browser tests: Playwright 1.63 + Chromium."])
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
wi.conditional_formatting.add(f"D2:D{il}", FormulaRule(formula=['LEFT(D2,5)="Fixed"'], fill=GREEN))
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
# 'Run in this cycle' and the last results are the user's: a rebuild keeps
# them (matched by feature + scenario, since case ids renumber).
def _previous_cycle_values():
    if not OUT.exists():
        return {}
    from openpyxl import load_workbook
    try:
        old = load_workbook(OUT)["Test Cases"]
    except (KeyError, OSError):
        return {}
    hdr = {c.value: c.column for c in old[1]}
    keep = [h for h in (cycle.COLUMN,) + cycle.RESULT_COLUMNS if h in hdr]
    out = {}
    for r in range(2, old.max_row + 1):
        key = cycle.case_key(old.cell(r, 2).value, old.cell(r, 4).value)
        out[key] = {h: old.cell(r, hdr[h]).value for h in keep}
    return out


_previous = _previous_cycle_values()
wt = wb.create_sheet("Test Cases")
header(wt, 1, ["Test case", "Feature", "Feature name / source", "Scenario / question", "Steps", "Expected result",
               "Type", "Priority", "Automated?", "Existing test / where", "Status",
               cycle.COLUMN, *cycle.RESULT_COLUMNS],
       [17, 8, 30, 50, 45, 60, 10, 8, 10, 42, 22, 11, 14, 11, 60])
for n, row in enumerate(TC_ROWS, 2):
    before = _previous.get(cycle.case_key(row[1], row[3]), {})
    flag = str(before.get(cycle.COLUMN) or "N").strip().upper()
    extra = [flag if flag in cycle.VALUES else "N"] + [before.get(h) for h in cycle.RESULT_COLUMNS]
    body(wt, n, row + extra)
    wt.cell(row=n, column=1).font = BOLD
    for col in (2, 7, 8, 9, 12, 13, 14):
        wt.cell(row=n, column=col).alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
tcl = len(TC_ROWS) + 1
wt.auto_filter.ref = f"A1:O{tcl}"
cycle.add_rules(wt, "L", tcl)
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
 ("pytest-cov", "Line coverage report on each run; current total 65.5%."),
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
ws0["A2"] = "Snapshot of branch claude/intelligent-babbage-dzo8rx, 28 Dec 2026. Counts below are formulas over the other sheets."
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
 ("Line coverage of app/ code, unit + browser tests (pytest-cov)", 0.655),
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
 ("THIS TEST CYCLE (Test Cases > Run in this cycle)", None),
 ("Y - selected, not run yet", f"=COUNTIF('Test Cases'!L2:L{tcl},\"Y\")"),
 ("P - passed", f"=COUNTIF('Test Cases'!L2:L{tcl},\"P\")"),
 ("F - failed", f"=COUNTIF('Test Cases'!L2:L{tcl},\"F\")"),
 ("C - cannot test (reason in Details)", f"=COUNTIF('Test Cases'!L2:L{tcl},\"C\")"),
 ("N - not in this cycle", f"=COUNTIF('Test Cases'!L2:L{tcl},\"N\")"),
 ("", None),
 ("QUESTION BANKS (docs/)", None),
 ("Questions listed", f"=COUNTA('Question Bank'!B2:B{ql})"),
 ("Reference answer ready in tests/eval", f"=COUNTIF('Question Bank'!K2:K{ql},\"Ready*\")"),
 ("Answer checked against a real model", f"=COUNTIF('Question Bank'!H2:H{ql},\"Yes\")"),
 ("Not checked", f"=COUNTIF('Question Bank'!H2:H{ql},\"No\")"),
 ("API questions (need the API registered in Saarthi)", f"=COUNTIF('Question Bank'!C2:C{ql},\"6 External APIs\")"),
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
_cov_row = 4 + next(i for i, (label, _) in enumerate(rows) if label.startswith("Line coverage"))
ws0.cell(row=_cov_row, column=3, value="Measured value, not a formula (pytest-cov run, 28 Dec 2026)").font = Font(name=F, size=9, italic=True)
r = len(rows) + 6
ws0.cell(row=r, column=1, value="How to read this workbook").font = BOLD
notes = [
 "Features & Testing - every feature in simple words, whether it is tested, what is missing and how to cover it. Filter by Tested? or Priority.",
 "Existing Tests - the 52 unit test files, 6 browser test files, the AI test file and the question-bank harness checks, and what each one checks.",
 "Bugs & Risks Found - problems seen while reviewing; 'Verified' means checked in the code or by running it.",
 "Question Bank - every question in the Lending and Manufacturing banks and LoanQestions.txt: what it needs, whether its answer is tested, blockers, and how to test it.",
 "Test Cases - every test case for every feature and every bank question: steps, expected result, whether it is automated and its status. Filter by Status or Priority.",
 "Run in this cycle (Test Cases, column L) - set Y on the cases to run, then: python scripts/coverage_workbook/run_cycle.py. Each Y becomes P (passed), F (failed) or C (cannot test, reason in Details). Everything else stays N.",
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
