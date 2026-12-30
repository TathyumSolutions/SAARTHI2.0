"""Build docs/Saarthi_Feature_Test_Coverage.xlsx (README + Test Cases) and
docs/TESTING_NOTES.md (features, bugs, plan, question bank).

    python scripts/coverage_workbook/build.py

Inputs, all in the repository:
  testcases.py (this folder)     -> feature test cases
  test_links.py (this folder)    -> the one test behind each row
  code_map.json (this folder)    -> "Code tested" (made by code_map.py)
  tests/eval/catalogue, expected -> question test cases
  docs/NBFC Lending Question Bank.docx, docs/Manufacturing Question Bank (2).docx,
  docs/LoanQestions.txt          -> question bank in TESTING_NOTES.md
  features, bugs, plan           -> written in this file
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
 ("Only PostgreSQL databases are queryable", "MySQL/Oracle/etc. can be saved but are never read or queried. FIXED (the telling part): Process now says this type can't be used for answers yet, instead of marking it processed.", "Fixed (30 Dec 2026)", "Verified by tests", "Yes (tests/test_database_processing.py)", "Add drivers to query other types."),
 ("Feedback can be saved as user 1", "Was: _resolve_feedback_user() fell back to user id 1 (so a deleted user's token saw user 1's chats). FIXED: refused with HTTP 401.", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_no_user_fallback.py)", "-"),
 ("AI budgets never count spend", "Was: no AI call was linked to a model configuration and the daily budget was never checked. FIXED: each cost row is linked to the user's configuration of that model, and chat and the gateway refuse a question once today's budget is used up.", "Fixed (30 Dec 2026)", "Verified by tests", "Yes (tests/test_settings_models_and_logs.py)", "-"),
 ("Unused code at 0% coverage", "Was: router_services.py, updated_router_services.py, database_services.py were imported nowhere (~560 lines; one printed part of the API key). FIXED: deleted.", "Fixed (28 Dec 2026)", "Verified (no imports)", "-", "-"),
 ("Live steps lost with several workers", "Was: steps lived in one process's memory. FIXED: with REDIS_URL set, steps are also published on Redis, so a browser connected to another worker gets them.", "Fixed (30 Dec 2026)", "Verified by tests (two real processes)", "Yes (tests/test_chats_steps_and_gateway.py)", "-"),
 ("Details popup is slow", "Was: opening Details re-read every database live (COUNT(*) and profiling). FIXED: it shows the schema saved when the database was last processed, with no live connection.", "Fixed (30 Dec 2026)", "Verified by tests", "Yes (tests/test_scale_and_outside_services.py)", "-"),
 ("Warehouse Builder page errors for new users", "Was: GET /api/warehouse/tables returned HTTP 500 for a user with no data sources. FIXED: returns an empty list; the page says to add data sources first.", "Fixed (28 Dec 2026)", "Verified by browser test", "Yes (test_pages_smoke.py)", "-"),
 ("Broken logo on the login page", "Was: saarthi_login.html asked for saarthi-logo.png, which the app does not have (404). FIXED: the page shows its built-in Saarthi mark; no missing file is requested.", "Fixed (28 Dec 2026)", "Verified by browser test", "Yes (test_pages_smoke.py)", "To use a real logo image, add it under app/static/images."),
 ("Saved model API keys are sent to the browser", "Was: model configuration responses included custom_key and the chat page kept it. FIXED: responses send has_custom_key only; the server looks the key up (own configuration, or one granted in Resource Mapping - same company alone is not enough since 30 Dec 2026).", "Fixed (28 Dec 2026)", "Verified by tests", "Yes (tests/test_model_key_privacy.py)", "-"),
 ("Debug prints may log secrets", "get_smart_response and chat_routes print inputs and full answers to stdout.", "Medium", "Partly verified (chat_routes.py prints full answer)", "No", "Replace print() with logging and redaction."),
 ("Data of one company reachable by another", "Was: another company could test your database connection, delete or overwrite your API by its name, use your warehouse target (whose script holds its password) and change the shared document-search settings; colleagues could read each other's query logs and use a company model key without a grant; model auto-fill worked without login as user 1; any user could run their own Python through the warehouse. FIXED: APIs belong to the creator's company (names unique per company; chat offers only own and granted APIs), every route checks owner/company/admin, and only an unchanged Saarthi-generated script can be executed.", "Fixed (30 Dec 2026)", "Verified by tests", "Yes (tests/test_api_connectors.py, test_sharing_and_connections.py, test_settings_models_and_logs.py, test_warehouse.py)", "-"),
 ("Wrong 'success' and crashes on uploads", "Was: Process said OK when the AI failed on every table; CSVs in UTF-16/Windows-1252 failed; a password-protected workbook gave HTTP 500; re-processing a document duplicated its pieces; the suggestions endpoint returned nothing; model changes were not audited; invalid document-search values were saved. FIXED: each now gives the right result or a clear message.", "Fixed (30 Dec 2026)", "Verified by tests", "Yes (tests/test_database_processing.py, test_spreadsheets_and_documents.py, test_chats_steps_and_gateway.py, test_settings_models_and_logs.py)", "-"),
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

# ======================================================================
# Output: the workbook has two sheets (README, Test Cases). Features, bugs,
# the plan and the question bank go to docs/TESTING_NOTES.md.
# ======================================================================
import ast  # noqa: E402
import json  # noqa: E402
import re  # noqa: E402

import qbank  # noqa: E402
import qcases  # noqa: E402
import record_results as rr  # noqa: E402
import test_links  # noqa: E402
import testcases  # noqa: E402

NOTES = DOCS / "TESTING_NOTES.md"
CODE_MAP = json.loads((HERE / "code_map.json").read_text(encoding="utf-8")) if (HERE / "code_map.json").exists() else {}
FEAT_NAME = {f"F{i:02d}": f[1] for i, f in enumerate(FEATURES, 1)}
EVAL_REF = re.compile(r"\beval:[\w,=\- ]+?(?=;|$)")


def tests_in(file: str) -> list:
    """Every test function in a test file, as junit names them (file::name)."""
    path = ROOT / file
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return [file]
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            names.append(node.name)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            names += [m.name for m in node.body
                      if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test")]
    return [f"{file}::{n}" for n in names] or [file]


def tests_for(fid: str, scenario: str, existing: str) -> list:
    linked = test_links.LINKS.get((fid, scenario))
    if linked is None:
        linked = [e.strip() for e in EVAL_REF.findall(existing or "")]
        linked += [r for r in rr.TEST_REF.findall(existing or "")
                   if (ROOT / r.split("::")[0]).is_file() and not r.startswith("tests/eval/catalogue")]
    out = []
    for t in linked:
        out += tests_in(t) if t.endswith(".py") else [t]
    return out or ["-"]


def humanize(test: str) -> str:
    name = test.split("::")[-1]
    return name[5:].replace("_", " ") if name.startswith("test_") else name


def automated(test: str) -> str:
    if test == "-" or test.startswith("manual:"):
        return "No - by hand"
    if test.startswith(("eval:", "tests/llm/")):
        return "Yes - needs AI model"
    return "Yes"


def code_tested(test: str) -> str:
    if test.startswith("eval:"):
        return "Whole answer pipeline: app/services/router_service.py and the track it picks"
    return "\n".join(CODE_MAP.get(test.split("[", 1)[0], []))


ROWS = []   # [case id, feature, feature name, scenario, steps, expected, type, priority, automated, test, code]
_seq = {}
for fid, scen, steps, exp, typ, pri, _auto, existing, _status in testcases.CASES:
    tests = tests_for(fid, scen, existing)
    for test in tests:
        _seq[fid] = _seq.get(fid, 0) + 1
        scenario = scen if len(tests) == 1 else f"{scen} - {humanize(test)}"
        kind = "Browser" if test.startswith("tests/e2e/") else "Manual" if test.startswith("manual:") else \
            "AI" if test.startswith("tests/llm/") else ("Unit" if typ in ("Manual", "-") else typ)
        ROWS.append([f"TC-{fid}-{_seq[fid]:02d}", fid, FEAT_NAME[fid], scenario, steps, exp, kind, pri,
                     automated(test), test, code_tested(test)])
for qid, fid, src, q, steps, exp, typ, pri, _auto, _existing, _status in qcases.question_cases():
    test = f"eval:{qid}"
    ROWS.append([f"TC-{qid}", fid, f"{FEAT_NAME[fid]} - {src}", q, steps, exp, typ, pri,
                 automated(test), test, code_tested(test)])

COLS = ["Test case", "Feature", "Feature name", "Scenario", "Steps", "Expected result", "Type", "Priority",
        "Automated?", "Test", "Code tested", cycle.COLUMN, "Status", "Run date", "Details"]
WIDTHS = [14, 8, 26, 46, 40, 48, 10, 8, 12, 52, 52, 10, 8, 11, 60]


def previous_values():
    """Run in this cycle and the last results are kept across a rebuild."""
    if not OUT.exists():
        return {}
    from openpyxl import load_workbook
    try:
        old = load_workbook(OUT)["Test Cases"]
    except (KeyError, OSError):
        return {}
    hdr = {c.value: c.column for c in old[1]}
    if "Test" not in hdr or "Status" not in hdr:
        return {}
    keep = [h for h in (cycle.COLUMN, "Status", "Run date", "Details") if h in hdr]
    out = {}
    for r in range(2, old.max_row + 1):
        key = cycle.case_key(old.cell(r, hdr["Feature"]).value, old.cell(r, hdr["Test"]).value,
                             old.cell(r, hdr["Scenario"]).value)
        out[key] = {h: old.cell(r, hdr[h]) for h in keep}
    return out


def header(ws, cols, widths):
    for i, (c, w) in enumerate(zip(cols, widths), 1):
        cell = ws.cell(row=1, column=i, value=c)
        cell.font, cell.fill, cell.border = HDR_FONT, HDR_FILL, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w


_previous = previous_values()
wb = Workbook()
readme = wb.active
readme.title = "README"
wt = wb.create_sheet("Test Cases")
header(wt, COLS, WIDTHS)
col = {h: i for i, h in enumerate(COLS, 1)}
for n, row in enumerate(ROWS, 2):
    before = _previous.get(cycle.case_key(row[1], row[9], row[3]), {})
    flag = str(before[cycle.COLUMN].value if cycle.COLUMN in before else "N").strip().upper()
    values = row + [flag if flag in cycle.RUN_VALUES else "N"] + [
        before[h].value if h in before else None for h in ("Status", "Run date", "Details")]
    for i, v in enumerate(values, 1):
        c = wt.cell(row=n, column=i, value=v)
        c.font, c.alignment, c.border = BODY, WRAP, BORDER
    if "Details" in before and before["Details"].hyperlink is not None:
        wt.cell(row=n, column=col["Details"]).hyperlink = before["Details"].hyperlink.target
        wt.cell(row=n, column=col["Details"]).font = Font(name=F, size=10, color="0563C1", underline="single")
    wt.cell(row=n, column=1).font = BOLD
    for h in ("Feature", "Type", "Priority", "Automated?", cycle.COLUMN, "Status", "Run date"):
        wt.cell(row=n, column=col[h]).alignment = Alignment(horizontal="center", vertical="top", wrap_text=True)
last = len(ROWS) + 1
L = {h: get_column_letter(i) for h, i in col.items()}
wt.auto_filter.ref = f"A1:{L['Details']}{last}"
wt.freeze_panes = "B2"
cycle.add_rules(wt, L[cycle.COLUMN], L["Status"], last)
for word, fill in (("Yes", GREEN), ("No - by hand", GREY), ("Yes - needs AI model", AMBER)):
    wt.conditional_formatting.add(f"{L['Automated?']}2:{L['Automated?']}{last}",
                                  CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))

# ---------------- README ----------------
TC = "'Test Cases'"
rng = lambda h: f"{TC}!{L[h]}2:{L[h]}{last}"  # noqa: E731
readme.column_dimensions["A"].width = 34
readme.column_dimensions["B"].width = 100
readme["A1"] = "Saarthi 2.0 - Test Cases"
readme["A1"].font = Font(name=F, size=14, bold=True)
readme["A2"] = ("Every test case for every feature and every question-bank question, the one test that checks it, "
                "the code it runs, and the result of the last run. Counts are formulas over the Test Cases sheet.")
readme["A2"].font = Font(name=F, size=9, italic=True)
lines = [
    ("RESULTS", None),
    ("Test cases", f"=COUNTA({rng('Test case')})"),
    ("P - passed", f'=COUNTIF({rng("Status")},"P")'),
    ("F - failed", f'=COUNTIF({rng("Status")},"F")'),
    ("C - cannot test", f'=COUNTIF({rng("Status")},"C")'),
    ("Not run yet", f'=B5-B6-B7-B8'),
    ("Marked Y for the next cycle", f'=COUNTIF({rng(cycle.COLUMN)},"Y")'),
    ("Automated (no AI needed)", f'=COUNTIF({rng("Automated?")},"Yes")'),
    ("Automated, needs a real AI model", f'=COUNTIF({rng("Automated?")},"Yes - needs AI model")'),
    ("Checked by hand", f'=COUNTIF({rng("Automated?")},"No - by hand")'),
    ("", None),
    ("COLUMNS", None),
    ("Test case / Feature", "Case id (TC-<feature>-<n>, or TC-<question id> for a bank question) and feature id (F01-F63)."),
    ("Scenario / Steps / Expected result", "What is checked, how, and what should happen."),
    ("Type / Priority", "Unit, API, Security, Integration, Browser, AI (calls a real model), AI eval (question bank), Manual. P1 = must work, P3 = nice to have."),
    ("Automated?", "Yes = runs with pytest, no AI key needed. Yes - needs AI model = calls a real model. No - by hand = check it yourself."),
    ("Test", "Exactly one test per row: file::function (open the file, search the function name). "
             "eval:<id> = a question-bank question. manual:<why> = checked by hand."),
    ("Code tested", "The app files and functions this test runs that most other tests do not (from a coverage run). "
                    "Start here to find the code behind a failure."),
    (cycle.COLUMN, "You set it: Y = run this case in the next cycle, N = skip it (default)."),
    ("Status", "Written by the run: P passed, F failed, C cannot test. You do not type it."),
    ("Run date / Details", "When it ran; why it failed or could not run. Browser tests link their screenshot here."),
    ("", None),
    ("HOW TO RUN", None),
    ("Only the cases marked Y", "python scripts/coverage_workbook/run_cycle.py   (or --select F07,F12 to mark features Y first)"),
    ("Everything, then record it", "python -m pytest tests --junitxml=test-results.xml\n"
                                   "python scripts/coverage_workbook/record_results.py --junit test-results.xml"),
    ("In Docker", "docker compose --profile test run --rm tests   (see tests/README_DOCKER.md)"),
    ("Refresh 'Code tested'", "python -m pytest tests --cov=app --cov-context=test --cov-report=\n"
                              "python scripts/coverage_workbook/code_map.py && python scripts/coverage_workbook/build.py"),
    ("", None),
    ("WHAT EACH KIND NEEDS", None),
    ("Unit, API, Security", "Nothing extra (SQLite in memory). Database cases use PostgreSQL from TEST_POSTGRES_URL "
                            "or DATABASE_URL; document cases use Qdrant at QDRANT_URL (default localhost:6333)."),
    ("Browser", "Playwright and Chromium (pip install -r tests/e2e/requirements.txt; playwright install chromium). "
                "A fake AI answers, so screens and flows are checked, not answer quality. Each browser test saves a "
                "screenshot in tests/e2e/artifacts/; the recorded run's screenshots are in docs/test_screenshots/."),
    ("Needs AI model", "OPENAI_API_KEY in .env (gpt-4o-mini is used), or SAARTHI_TEST_MODEL plus that model's key. "
                       "Without it these rows are C."),
    ("Question bank (eval:)", "A running Saarthi with the demo data and a real model: EVAL_BASE_URL, EVAL_EMAIL, "
                              "EVAL_PASSWORD (tests/eval/README.md)."),
    ("", None),
    ("MORE", None),
    ("Features, bugs found, plan", "docs/TESTING_NOTES.md (generated with this workbook by build.py)."),
    ("Edit cases", "scripts/coverage_workbook/testcases.py and test_links.py, then run build.py: "
                   "Run in this cycle, Status, Run date and Details are kept."),
]
for i, (label, val) in enumerate(lines, 4):
    a = readme.cell(row=i, column=1, value=label)
    if val is None:
        a.font = Font(name=F, size=10, bold=True, color="1F3864")
        continue
    a.font = BOLD
    a.alignment = WRAP
    b = readme.cell(row=i, column=2, value=val)
    b.font, b.alignment = BODY, WRAP
    if isinstance(val, str) and not val.startswith("="):
        readme.row_dimensions[i].height = 15 * (1 + val.count("\n") + len(val) // 110)
for row_i, fill in ((6, GREEN), (7, RED), (8, AMBER)):
    readme.cell(row=row_i, column=2).fill = fill
    readme.cell(row=row_i, column=2).alignment = Alignment(horizontal="left")

wb.save(OUT)


# ---------------- docs/TESTING_NOTES.md ----------------
def md(v) -> str:
    return " ".join(str("" if v is None else v).split()).replace("|", "\\|")


def table(head, rows):
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(md(v) for v in r) + " |" for r in rows]
    return "\n".join(out)


QROWS = (qbank.bank_rows(DOCS) + qbank.API + qbank.refusal_rows() + qbank.loanq_rows(DOCS / "LoanQestions.txt"))
notes = [
    "# Saarthi 2.0 - Testing notes",
    "",
    "Generated by `scripts/coverage_workbook/build.py` together with "
    "`docs/Saarthi_Feature_Test_Coverage.xlsx` (the test cases and their results). Edit the lists in build.py, "
    "not this file.",
    "",
    "## Features",
    "",
    table(["ID", "Area", "Feature", "What it does", "Build status", "Tested?", "Gaps", "How to cover"],
          [[f"F{n:02d}", f[0], f[1], f[2], f[3], f[4], f[7], f[8]] for n, f in enumerate(FEATURES, 1)]),
    "",
    "## Bugs and risks found",
    "",
    table(["#", "Problem", "Detail", "Severity", "How we know", "Caught by a test?", "Fix + test"],
          [[n, *i] for n, i in enumerate(ISSUES, 1)]),
    "",
    "## Coverage plan",
    "",
    table(["Phase", "Effort", "Goal", "What to do", "Done when"], PLAN),
    "",
    "## Question bank",
    "",
    "Each question is also a test case (TC-<id>) in the workbook; the run marks it C until a real model is configured.",
    "",
    table(["Source", "ID", "Category", "Question", "Data needed", "Expected", "Track", "Answer tested?"],
          [r[:8] for r in QROWS]),
    "",
]
NOTES.write_text("\n".join(notes), encoding="utf-8")
print(f"saved {OUT.relative_to(ROOT)} ({len(ROWS)} test cases) and {NOTES.relative_to(ROOT)}")
