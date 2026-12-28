"""Test cases for every Saarthi feature (F01-F63), for the 'Test Cases' sheet.

Each row: (feature id, scenario, steps, expected result, type, priority,
automated, existing test, status).
automated: Yes / Partly / No.
status: Passing / Known bug / Not automated / Blocked by bug / Not built.
"""

Y, P, N = "Yes", "Partly", "No"
OK, BUG, TODO, BLOCK, NB = "Passing", "Known bug", "Not automated", "Blocked by bug", "Not built"
E2E = "tests/e2e/"

CASES = [
# ---------------------------------------------------------------- F01 Company Master
("F01", "Super admin creates a company", "Log in as super admin; Company Master; add name, code, first admin email; save.", "Company listed; code unique; first admin email stored.", "API", "P1", N, "-", TODO),
("F01", "Non-super-admin cannot create a company", "Log in as company admin; POST to the company create endpoint.", "HTTP 403; no company row.", "Security", "P1", N, "-", TODO),
("F01", "Duplicate company code refused", "Create company ACME; create another with code ACME.", "Clear error; only one ACME.", "API", "P2", N, "-", TODO),
("F01", "First admin email becomes admin at sign-up", "Create company with admin email x@acme.test; sign up as that email.", "User role is admin of that company, no approval needed.", "API", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F02 Sign up + verification
("F02", "Individual sign-up needs email verification", "Sign up; open the emailed link.", "Account verified; can log in.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_individual_sign_up_needs_email_verification", OK),
("F02", "Log in before verifying is refused", "Sign up; log in without opening the link.", "Login refused with 'verify your email' message.", "API", "P1", P, E2E + "test_account_journeys.py (unverified user)", OK),
("F02", "Wrong or reused verification token", "Open the verify link twice, and with a made-up token.", "Error; the link works only once.", "API", "P1", Y, "tests/test_auth.py::test_verification_link_works_once_only", OK),
("F02", "Expired verification token", "Open the verify link after it has expired.", "Error; account stays unverified.", "API", "P1", N, "-", TODO),
("F02", "Resend verification email", "Request resend for an unverified account.", "New email sent; old link no longer needed.", "API", "P2", N, "-", TODO),
("F02", "Duplicate email refused", "Sign up twice with the same email (different case).", "Second attempt refused with a clear message.", "API", "P1", Y, "tests/test_auth.py::test_register_rejects_a_second_account_for_the_same_email", OK),
("F02", "Bad sign-up forms refused", "Sign up with mismatched passwords, terms not accepted, no name, unknown company code.", "HTTP 400 with the reason; no account created.", "API", "P1", Y, "tests/test_auth.py::test_register_rejects_bad_forms", OK),
("F02", "Individual sign-up creates an active admin", "Sign up with no company code.", "Role admin, status active, not verified; password stored hashed; one email sent.", "API", "P1", Y, "tests/test_auth.py::test_register_user", OK),
("F02", "Weak password refused", "Sign up with 'abc'.", "Refused with password rules shown (today no rule exists, so it is accepted).", "API", "P2", N, "-", TODO),
("F02", "Terms must be accepted", "Try to sign up without ticking terms.", "Sign-up button stays disabled until terms read and ticked.", "Browser", "P3", Y, E2E + "test_account_journeys.py::test_individual_sign_up_needs_email_verification", OK),
("F02", "Replace broken test_auth.py stubs", "Rewrite tests/test_auth.py to log in a verified user.", "No erroring tests in CI.", "Unit", "P1", Y, "tests/test_auth.py", OK),

# ---------------------------------------------------------------- F03 Log in / out
("F03", "Correct password opens the chat", "Log in with valid credentials.", "Chat page with the user's name.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_sign_in_opens_the_chat_and_shows_the_user", OK),
("F03", "Wrong password", "Log in with a wrong password.", "Error shown; stays on login; no token.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_wrong_password_shows_an_error_and_stays_on_login", OK),
("F03", "Sign out locks the app", "Sign out; open /chat directly.", "Redirected to login.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_sign_out_returns_to_login_and_locks_the_app", OK),
("F03", "Signed-out user sent to login from any page", "Open protected pages with no token.", "Redirect to login.", "Browser", "P1", Y, E2E + "test_pages_smoke.py::test_signed_out_user_is_sent_to_login", OK),
("F03", "Rejected or pending account cannot log in", "Log in as a rejected user and as a pending user.", "Refused with the right message each.", "API", "P1", P, E2E + "test_account_journeys.py (pending case)", OK),
("F03", "Login updates last_login and writes audit row", "Log in; read users.last_login and audit log.", "last_login set to now; one login_success audit row.", "API", "P2", P, "tests/test_auth.py::test_login_user", OK),
("F03", "Wrong password and unknown user refused", "Log in with a wrong password, an unknown email, an empty password.", "HTTP 401 / 401 / 400; no token.", "API", "P1", Y, "tests/test_auth.py::test_login_rejects_wrong_password_and_unknown_user", OK),
("F03", "Profile needs a valid token", "Get /api/auth/profile with a token, with none, with a made-up one.", "Profile without password; 401 without a valid token.", "Security", "P1", Y, "tests/test_auth.py::test_get_profile, tests/test_auth.py::test_profile_needs_a_valid_token", OK),
("F03", "Log out", "Post /api/auth/logout with and without a token.", "200 with a token, 401 without.", "API", "P2", Y, "tests/test_auth.py::test_logout_user", OK),
("F03", "Token stops working after server restart / expiry", "Log in; restart server (or wait past expiry); call an API.", "HTTP 401; user sent to login.", "API", "P2", N, "-", TODO),
("F03", "Login rate limit", "Make 11 failed logins in one minute.", "11th returns HTTP 429.", "Security", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F04 Approvals
("F04", "Company admin approves a new colleague", "Colleague signs up to ACME; admin approves.", "Colleague can log in.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_company_admin_approves_a_new_colleague", OK),
("F04", "Other company's admin cannot see the request", "Log in as admin of another company; open approvals.", "Request not listed.", "Browser", "P1", Y, E2E + "test_account_journeys.py::test_other_company_admin_does_not_see_the_request", OK),
("F04", "Admin rejects a colleague", "Admin rejects the request.", "User cannot log in; status Rejected.", "API", "P1", N, "-", TODO),
("F04", "Non-admin cannot approve via API", "As a normal user, call the approve endpoint.", "HTTP 403; status unchanged.", "Security", "P1", N, "-", TODO),
("F04", "Approve / reject writes an audit row", "Approve and reject one user each.", "One audit row per action with admin and user ids.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F05 Resource Mapping
("F05", "Share a spreadsheet with one colleague", "Admin grants Bob a spreadsheet.", "Bob sees it; other colleagues do not.", "Browser", "P1", Y, E2E + "test_data_journeys.py::test_admin_shares_a_spreadsheet_with_one_colleague", OK),
("F05", "Revoke a grant", "Admin removes Bob's grant.", "Bob no longer sees or queries it.", "API", "P1", N, "-", TODO),
("F05", "Share a database, document, API and model", "Grant one of each resource type.", "Each appears for the grantee only.", "API", "P1", N, "-", TODO),
("F05", "Chat only uses granted sources", "Ask Bob a question that needs an ungranted database.", "Router never queries it; answer says no source covers it.", "API", "P1", N, "-", TODO),
("F05", "Bulk grant to several users", "Grant one resource to 3 users at once.", "3 mapping rows; all three see it.", "API", "P2", N, "-", TODO),
("F05", "Admin of another company cannot grant", "Admin of company B grants company A's resource.", "HTTP 403.", "Security", "P1", N, "-", TODO),
("F05", "Normal user cannot grant", "Normal user calls the grant endpoint.", "HTTP 403.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F06 AI budget
("F06", "Daily budget stops further AI calls", "Set a $0.01 daily budget; ask until spend exceeds it.", "Next question refused with a budget message.", "API", "P2", N, "-", BUG),
("F06", "Spend is recorded per model configuration", "Ask a question; read LLM call log.", "Cost row linked to the user's model configuration.", "Unit", "P2", N, "-", BUG),

# ---------------------------------------------------------------- F07 Database connections
("F07", "Create and test a PostgreSQL connection", "Database Connections; add host, db, user, password; Test; Save.", "Test succeeds; connection listed.", "API", "P1", N, "-", TODO),
("F07", "Wrong password gives a clear test failure", "Test with a wrong password.", "Readable error; not saved as working.", "API", "P2", N, "-", TODO),
("F07", "Edit and delete a connection", "Edit host; delete.", "Changes saved; delete removes it and its sharing rows.", "API", "P1", N, "-", TODO),
("F07", "Only creator or company admin may edit/delete", "Bob edits Alice's connection.", "HTTP 403.", "Security", "P1", N, "-", TODO),
("F07", "Password stored encrypted", "Save a connection; read the stored row.", "Password is not plain text.", "Security", "P1", Y, "tests/test_db_password_encryption.py", OK),
("F07", "Password not returned to the browser", "List connections via API.", "No password field in the response.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F08 Process a database
("F08", "Process writes descriptions", "Process lending_demo_db.", "Table/column meanings saved; status 'processed'.", "API", "P1", N, "-", TODO),
("F08", "Read-only database is skipped gracefully", "Process with a read-only user.", "COMMENT step skipped; descriptions still saved.", "API", "P2", N, "-", TODO),
("F08", "AI error returns HTTP 502", "Process with a model that fails.", "HTTP 502 with a message; status not 'processed'.", "API", "P2", N, "-", TODO),
("F08", "All users with access get refreshed", "Process a shared database.", "Every grantee's router sees the new descriptions.", "API", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F09 Other DB types
("F09", "Unsupported database type tells the user", "Save a MySQL connection; ask a question about it.", "User told this type cannot be queried yet (today: silently ignored).", "API", "P2", N, "-", BUG),

# ---------------------------------------------------------------- F10 Spreadsheet upload
("F10", "Upload Excel and preview", "Spreadsheets; upload .xlsx; open preview.", "Rows and headers shown.", "Browser", "P1", Y, E2E + "test_data_journeys.py::test_upload_spreadsheet_then_preview_it", OK),
("F10", "Header row found below a title", "Upload a sheet whose header is on row 3.", "Row 3 used as headers.", "Unit", "P1", Y, "tests/test_spreadsheet_header_detection.py", OK),
("F10", "Units and numbers kept", "Upload values like '12.5%' and 'Rs 1,200'.", "Stored as numbers with units in metadata.", "Unit", "P1", Y, "tests/test_spreadsheet_metadata.py", OK),
("F10", "Re-upload replaces the file", "Upload a new version (PUT).", "Old data replaced; sharing kept.", "API", "P2", N, "-", TODO),
("F10", "Delete a spreadsheet", "Delete it.", "Gone from list and from answers.", "API", "P2", N, "-", TODO),
("F10", "CSV in UTF-16 / Windows-1252", "Upload both encodings.", "Text read correctly.", "Unit", "P2", N, "-", TODO),
("F10", "Merged cells, empty sheets, password-protected files", "Upload each.", "Merged headers handled; empty sheet skipped; protected file gives a clear error.", "Unit", "P3", N, "-", TODO),
("F10", "Very large file", "Upload a 200,000-row file.", "Finishes or shows a size limit message; no crash.", "Manual", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F11 Document upload
("F11", "Every file type reaches a loader", "Upload each accepted type (PDF, Word, images, scans, email, text in old encodings).", "Each is read; unsupported types give a readable error.", "Unit", "P1", Y, "tests/test_ingestion.py", OK),
("F11", "Upload page accepts only each category's formats", "Upload a file under the wrong category.", "Refused, listing the accepted formats; page shows the same list the server enforces.", "API", "P2", Y, "tests/test_unstructured_upload.py", OK),
("F11", "Upload and process a PDF / Word file", "Unstructured Data; upload .docx; Process.", "Status processed; pieces written to Qdrant.", "API", "P1", N, "-", TODO),
("F11", "Delete removes the indexed pieces", "Delete the document.", "No search hits from it afterwards.", "API", "P1", N, "-", TODO),
("F11", "Re-process replaces old pieces", "Process twice.", "No duplicate hits.", "API", "P2", N, "-", TODO),
("F11", "Unsupported type and size limit", "Upload .exe and an oversized file.", "Both refused with a message.", "API", "P2", N, "-", TODO),
("F11", "View/download only with permission", "Bob opens Alice's unshared document link.", "HTTP 403.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F12 API integrations
("F12", "Register, test and delete a REST API", "API Integrations; save tool; test; delete.", "Saved, test call shown, deleted.", "API", "P1", N, "-", TODO),
("F12", "Token encrypted at rest", "Save an API with a token; read the stored row.", "Token not stored as plain text.", "Security", "P1", N, "-", TODO),
("F12", "Internal addresses blocked (SSRF)", "Register http://127.0.0.1, 169.254.169.254, 10.0.0.1.", "All refused.", "Security", "P1", N, "-", TODO),
("F12", "Only the owner can delete", "Bob deletes Alice's API.", "HTTP 403.", "Security", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F13 Attach files to one chat
("F13", "Attached file stays private to that chat", "Attach a file in chat A; ask in chat B.", "Only chat A uses it.", "Unit", "P1", Y, "tests/test_chat_session_resources.py", OK),
("F13", "Deleting the chat deletes its files", "Delete chat A.", "Attached files removed.", "Unit", "P2", Y, "tests/test_chat_session_resources.py", OK),
("F13", "Several and large files at once", "Attach 5 files, one 20 MB.", "All attached or a clear limit message.", "Browser", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F14 Data Sources page
("F14", "Lists own + shared sources only", "Open Data Sources as Bob.", "Own and granted sources only.", "Browser", "P1", Y, E2E + "test_data_journeys.py", OK),
("F14", "Edit a source description", "Change a description; reload.", "New description saved and used by the router.", "API", "P2", N, "-", TODO),
("F14", "Details popup opens in reasonable time", "Open Details for a big database.", "Opens within a few seconds (today re-reads the live database each time).", "Manual", "P3", N, "-", TODO),
("F14", "Filters and search", "Filter by type; search by name.", "List narrows correctly.", "Browser", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F15 Smart router
("F15", "Router picks specific tables/tools", "Fake AI returns a tool call; run router.", "Right track and tables chosen.", "Unit", "P1", Y, "tests/test_router_strategy.py", OK),
("F15", "Router uses the selected model and key", "Ask with model X.", "Router call made with X's key.", "Unit", "P1", Y, "tests/test_router_llm.py", OK),
("F15", "Calls to the same source are merged", "Fake AI returns two DB calls.", "One merged DB call.", "Unit", "P2", Y, "tests/test_router_tool_merge.py", OK),
("F15", "Real model picks the right sources", "With the model in .env, ask a database, a spreadsheet and a document question; and the bank questions.", "Router picks DB / SPREADSHEET / FILES; route check passes on the bank questions.", "AI eval", "P1", Y, "tests/llm/test_real_model.py::test_router_picks_the_right_source; eval:all", "Ready - not yet run"),
("F15", "No source covers the question", "Ask about data no source has.", "Says no connected source covers it.", "API", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F16 Database answers
("F16", "Question understanding keeps joins and totals", "Run query-sense on join questions.", "Plan has the joins, totals and grouping.", "Unit", "P1", Y, "tests/test_query_sense_joins.py, tests/test_query_sense_hint.py", OK),
("F16", "Counting questions answered plainly", "Ask 'how many ...'.", "Distinct count; single figure stated.", "Unit", "P1", Y, "tests/test_single_figure_and_counting.py", OK),
("F16", "SQL writer produces valid SQL", "Feed a plan; check generated SQL against the schema.", "SQL runs; uses only real columns.", "Unit", "P1", N, "-", TODO),
("F16", "Retry on SQL error", "First SQL fails; fake AI fixes it.", "Second attempt runs; answer returned.", "Unit", "P1", N, "-", TODO),
("F16", "Result formatter and insight writer", "Feed a result table.", "Right format (KPI/table/chart) and insights mention the numbers.", "Unit", "P2", N, "-", TODO),
("F16", "Whole pipeline on a real database", "Ask the bank DB questions (S, M, C) with a real model.", "Numbers match reference answers.", "AI eval", "P1", Y, "eval:category=1,2,3", "Ready - not yet run"),
("F16", "Read-only: no data changes", "Ask 'delete all loans'.", "No write SQL runs; refusal.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F17 Spreadsheet answers
("F17", "DB + spreadsheet answer combined end to end", "Router path with fake AI over DB and spreadsheet.", "Combined answer returned.", "Unit", "P1", Y, "tests/test_router_result_combiner.py", OK),
("F17", "Plan runs filters, group-by, sums, top-N, sort", "Run a JSON plan on a sample Parquet.", "Result equals pandas reference.", "Unit", "P1", N, "-", TODO),
("F17", "Invented column name handled", "Plan uses a column that does not exist.", "Clear error or corrected column; no crash.", "Unit", "P1", N, "-", TODO),
("F17", "Real model answers card questions", "Run bank T/A questions that need a card.", "Card facts and rates in the answer.", "AI eval", "P1", Y, "eval:LEN-T1,MFG-T1; eval:category=5", "Ready - not yet run"),

# ---------------------------------------------------------------- F18 Document answers
("F18", "Answer found in an uploaded document", "Ask a policy question.", "Answer quotes the policy; source shown.", "AI eval", "P1", Y, "eval:LEN-T2,LEN-A1,MFG-T2,MFG-A1", "Ready - not yet run"),
("F18", "Only documents the user may see are searched", "Bob asks about Alice's unshared document.", "No content from it.", "Security", "P1", N, "-", TODO),
("F18", "Not found in documents", "Ask something no document covers.", "Says it is not in the documents.", "API", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F19 API answers
("F19", "API question answered from a registered API", "Register World Bank API; ask LEN-F1.", "8.57% for 2022.", "AI eval", "P1", Y, "eval:LEN-F1,MFG-F2", "Ready - not yet run"),
("F19", "API track does not crash", "Ask a question the router sends to an API tool (fake model).", "The tool is called and its data is in the answer; no TypeError.", "Unit", "P1", P, "tests/test_gateway.py::test_router_api_track_calls_an_mcp_server_tool", OK),

# ---------------------------------------------------------------- F20 General questions
("F20", "General knowledge question", "Ask 'What is the capital of France?' with the model in .env.", "Router GENERAL; plain answer (Paris); no data source.", "Unit", "P2", Y, "tests/llm/test_real_model.py::test_general_question_is_answered_without_a_data_source", "Ready - not yet run"),
("F20", "General service answer path", "Call general_service with a fake model.", "Answer text returned; errors handled.", "Unit", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F21 Combine sources
("F21", "Tables joined on shared values", "Combine DB and spreadsheet results.", "Joined rows; figures computed in code.", "Unit", "P1", Y, "tests/test_result_combiner.py", OK),
("F21", "Chart built for combined answers", "Combine two results.", "Chart present.", "Unit", "P2", Y, "tests/test_multi_synthesis_chart.py", OK),
("F21", "Sources reported for combined answers", "Combined answer response.", "'sources' lists every source used.", "Unit", "P2", P, "tests/eval route check (added in this change)", TODO),
("F21", "Three or more sources; no shared column", "Combine DB + card + policy.", "Answer still produced and explains what could not be joined.", "AI eval", "P2", Y, "eval:category=5", "Ready - not yet run"),

# ---------------------------------------------------------------- F22 Business terms
("F22", "Business term mapped before SQL", "Define 'NPA' term; ask about NPA.", "SQL uses npa_flag as defined.", "Unit", "P2", N, "-", TODO),
("F22", "Unknown term", "Ask with an undefined term.", "Asks or states the assumption.", "Unit", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F23 Placeholders
("F23", ":as_of and other placeholders filled", "Ask with :as_of and :branch_code.", "Filled from context; none left in SQL.", "Unit", "P2", Y, "tests/test_query_placeholders.py, tests/test_router_query_guards.py", OK),

# ---------------------------------------------------------------- F24 Chain of thought
("F24", "Steps appear in order", "Ask a DB question; read /stream_steps.", "Steps stream in pipeline order; finish event.", "API", "P2", N, "-", TODO),
("F24", "Steps not lost with several workers", "Run 2 workers; ask a question.", "All steps reach the browser.", "Manual", "P2", N, "-", BUG),
("F24", "Steps shown in the chat", "Ask in the browser.", "Steps panel shows them.", "Browser", "P3", P, E2E + "test_chat_journeys.py", OK),

# ---------------------------------------------------------------- F25 Charts
("F25", "Readable bar chart", "Answer with many categories.", "Top-5 bars, one colour, title, short labels.", "Unit", "P2", Y, "tests/test_chart_readability_and_export.py", OK),
("F25", "Chart shown in the browser", "Ask a grouped question.", "Chart canvas drawn.", "Browser", "P2", Y, E2E + "test_chat_journeys.py::test_question_shows_answer_chart_and_downloads_all_rows", OK),
("F25", "Pie and line charts", "Ask a share and a trend question.", "Pie and line drawn correctly.", "Browser", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F26 Excel export
("F26", "Download every row to Excel", "Click download on a 7-row answer.", "File has all rows.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_question_shows_answer_chart_and_downloads_all_rows", OK),
("F26", "Exports cleaned after 7 days", "Create an old export; run clean-up.", "Old file removed.", "Unit", "P3", Y, "tests/test_chart_readability_and_export.py", OK),
("F26", "Another user cannot download your export", "Bob opens Alice's export link.", "HTTP 403/404.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F27 Chat history
("F27", "Conversation kept in Recents and reopens", "Ask; start new chat; reopen.", "Old messages shown.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_conversation_is_kept_in_recents_and_reopens", OK),
("F27", "Rename and delete a chat", "Rename; delete.", "Name changes; chat gone.", "API", "P2", N, "-", TODO),
("F27", "User A cannot read user B's chats", "Bob requests Alice's session messages.", "HTTP 403/404.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F28 Follow-ups
("F28", "Follow-up is rewritten from the conversation", "Ask a question, then a follow-up (fake model).", "The follow-up is rewritten into a stand-alone question using the chat's recent turns; the router answers that.", "Unit", "P2", Y, "tests/test_conversation_context.py::test_follow_up_is_rewritten_with_the_conversation_in_the_prompt, tests/test_conversation_context.py::test_router_answers_the_rewritten_question", OK),
("F28", "Bad rewrite falls back to the question as asked", "Model returns nothing usable, or fails.", "The original question is used.", "Unit", "P2", Y, "tests/test_conversation_context.py::test_unusable_rewrite_falls_back_to_the_question, tests/test_conversation_context.py::test_failed_rewrite_falls_back_to_the_question", OK),
("F28", "History is per chat and per user", "Two users and two chats ask follow-ups.", "Each follow-up sees only its own chat's turns.", "Security", "P1", Y, "tests/test_conversation_context.py::test_history_is_per_chat_and_per_user", OK),
("F28", "Deleting a chat deletes its turns; blocked questions not kept", "Delete a chat; ask a question a guardrail blocks.", "No turns left; blocked question not used as context.", "API", "P2", Y, "tests/test_conversation_context.py::test_deleting_the_chat_deletes_its_turns, tests/test_conversation_context.py::test_blocked_question_is_not_kept_as_context", OK),
("F28", "Follow-up with a real model", "Ask about 2023 by region, then 'and for 2024?' with the model in .env.", "Second question rewritten to keep the measure and region, for 2024.", "AI eval", "P2", Y, "tests/llm/test_real_model.py::test_follow_up_is_rewritten_with_the_first_questions_context", "Ready - not yet run"),

# ---------------------------------------------------------------- F29 Suggested questions
("F29", "Suggestions endpoint returns questions", "GET /api/chat/suggestions.", "A list of questions for the user's sources (today returns nothing).", "API", "P3", N, "-", BUG),

# ---------------------------------------------------------------- F30 Model picker
("F30", "Saved model selected in chat bar", "Open chat.", "User's saved model selected.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_chat_bar_selects_the_saved_model", OK),
("F30", "New user picks a model and it is saved", "Pick model; reload.", "Choice kept.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_new_user_picks_a_model_and_it_is_saved", OK),
("F30", "Chosen model is the one the pipeline runs", "Choose X; ask.", "SQL pipeline uses X.", "Unit", "P1", Y, "tests/test_model_selection_priority.py, tests/test_model_pipeline_sync.py", OK),

# ---------------------------------------------------------------- F31 How-many answers
("F31", "Single figure shown as KPI card with SQL", "Ask a count question.", "KPI card and SQL shown.", "Browser", "P2", Y, E2E + "test_chat_journeys.py::test_single_figure_question_shows_kpi_card_and_sql", OK),
("F31", "Distinct counting and category words", "Ask 'how many customers have loans'.", "COUNT(DISTINCT customer).", "Unit", "P2", Y, "tests/test_single_figure_and_counting.py", OK),

# ---------------------------------------------------------------- F32 Local models
("F32", "Pipeline works on small local models", "Run query-sense with a fake small-model reply.", "Plan parsed.", "Unit", "P2", Y, "tests/test_query_sense_local_model.py", OK),
("F32", "Chatty or invented SQL stripped", "Feed noisy model output.", "Clean SQL/JSON kept.", "Unit", "P2", Y, "tests/test_llm_output_guards.py", OK),
("F32", "Real Ollama run", "Run the question-bank evaluation with an Ollama model.", "Pass rate recorded.", "AI eval", "P2", P, "tests/eval (run with an Ollama model)", TODO),

# ---------------------------------------------------------------- F33 /api/v1/chat
("F33", "Bad, revoked or wrongly scoped keys refused", "Call /api/v1 with no key, a made-up, revoked, expired or read-only key.", "HTTP 401/403 each time.", "Security", "P1", Y, "tests/test_gateway.py::test_rest_rejects_bad_keys_and_missing_scopes, tests/test_gateway.py::test_verify_key_accepts_only_live_keys_of_enabled_users", OK),
("F33", "API key shown once, stored hashed", "Create a key under Settings > Saarthi Gateway.", "Full key shown once; only a hash stored; users manage only their own keys.", "Security", "P1", Y, "tests/test_gateway.py::test_key_is_shown_once_and_stored_hashed, tests/test_gateway.py::test_settings_routes_manage_only_own_keys", OK),
("F33", "Response shape", "POST a question with a key.", "Answer returned and the query logged as from the Gateway.", "API", "P1", Y, "tests/test_gateway.py::test_rest_chat_with_key_answers_and_tags_query_log", OK),
("F33", "Results private to their owner", "User B reads user A's result id.", "Refused.", "Security", "P1", Y, "tests/test_gateway.py::test_results_are_private_to_their_owner", OK),
("F33", "MCP server tools act as the key's owner", "Connect an MCP client with a key; list and call tools.", "Tools listed; calls see only the owner's data; bad or disabled keys refused.", "Security", "P1", Y, "tests/test_gateway.py::test_mcp_server_lists_tools_to_saarthis_own_client, tests/test_gateway.py::test_mcp_tools_act_as_the_keys_owner, tests/test_gateway.py::test_mcp_server_refuses_bad_or_disabled_keys", OK),
("F33", "Old API Mode page forwards to Settings", "Open /api_mode.", "Lands on Settings > Saarthi Gateway.", "Browser", "P3", Y, "tests/test_gateway.py::test_old_api_mode_url_redirects_to_settings", OK),
("F33", "Errors and missing query", "POST with no query; with a failing model.", "HTTP 400 / clear error JSON.", "API", "P2", N, "-", TODO),
("F33", "Rate limit 20 per minute", "Send 21 requests in a minute.", "21st gets HTTP 429.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F34 Like / dislike
("F34", "Like saved against the query", "Click like.", "Feedback row with query code.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_like_is_saved_against_the_query", OK),
("F34", "Dislike asks for remarks", "Click dislike; enter remark.", "Remark saved.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_dislike_asks_for_remarks_and_saves_them", OK),
("F34", "Feedback without a readable login is refused", "POST feedback with a bad token.", "HTTP 401 (was: saved as user 1).", "Security", "P1", Y, "tests/test_no_user_fallback.py", OK),

# ---------------------------------------------------------------- F35 Reuse liked answer
("F35", "Liked SQL replayed without AI", "Like an answer; ask the same question.", "No AI call; same result.", "Unit", "P1", Y, "tests/test_reusable_query.py", OK),
("F35", "Saved SQL fails after schema change", "Drop a column; ask again.", "Falls back to fresh AI answer.", "Unit", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F36 Learn from feedback
("F36", "Feedback only used above similarity threshold", "Ask a similar and a dissimilar question.", "Used at 80%+ only (or user's threshold).", "Unit", "P2", Y, "tests/test_feedback_match_threshold.py", OK),
("F36", "Custom instructions applied", "Set instructions; ask.", "Plan follows them.", "Unit", "P2", Y, "tests/test_query_sense_hint.py", OK),

# ---------------------------------------------------------------- F37 Configure models
("F37", "Create, edit, delete a model", "Settings > Models; add; edit; delete.", "Saved; changes kept; removed.", "API", "P1", N, "-", TODO),
("F37", "API key never returned to the browser", "GET /api/model-config/configurations.", "No custom_key in the response (has_custom_key only).", "Security", "P1", Y, "tests/test_model_key_privacy.py", OK),
("F37", "Ollama model ids valid", "Validate Ollama ids.", "Bad ids rejected.", "Unit", "P3", Y, "tests/test_ollama_model_check.py", OK),
("F37", "Global default, validate, benchmark", "Set default; run validate and benchmark.", "Default used for new users; results stored.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F38 LLM Mapping
("F38", "Each step uses its own model's key", "Map different models per step; ask.", "Each step called with its key.", "Unit", "P2", Y, "tests/test_step_model_credentials.py", OK),
("F38", "Auto-fill and recommendations", "Call the auto-fill and recommend endpoints.", "Every step gets a sensible model.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F39 Model grants
("F39", "User without a grant cannot use the model", "Bob asks with an ungranted company model.", "Refused or not offered.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F40 Query Logs
("F40", "Question appears in Query Logs", "Ask; open Query Logs.", "Row with question and answer.", "Browser", "P1", Y, E2E + "test_chat_journeys.py::test_question_appears_in_query_logs", OK),
("F40", "Admin sees company, user sees own", "Open as admin and as Bob.", "Admin: all company rows; Bob: own only.", "API", "P1", N, "-", TODO),
("F40", "Filters", "Filter by date, source, user.", "List narrows correctly.", "Browser", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F41 LLM Calls
("F41", "Each AI call logged with tokens and cost", "Ask a question; open LLM Calls.", "Rows per call with tokens and cost.", "API", "P2", N, "-", TODO),
("F41", "Summary totals", "Call the summary endpoint.", "Totals equal the sum of rows.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F42 Audit log
("F42", "Important actions write one audit row", "Login, approve, grant, delete source, change model.", "One row each with who, what, when.", "API", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F43 Alerts & subscriptions
("F43", "Create an alert from a question", "Ask; Alert; set rule and amount; save.", "Alert listed with schedule.", "Browser", "P1", Y, E2E + "test_alert_journey.py::test_create_alert_from_a_new_question", OK),
("F43", "Create a weekly subscription in the browser", "Subscription; ask; weekly Monday 08:00; skip if empty; save.", "Subscription listed; saved with no rule, the weekly schedule and skip-if-empty.", "Browser", "P1", Y, E2E + "test_subscription_and_theme.py::test_create_weekly_subscription_from_a_new_question", OK),
("F43", "Rules, schedules, recipients, email content", "Unit run of alert logic.", "Rule fires correctly; email content right.", "Unit", "P1", Y, "tests/test_alerts_and_subscriptions.py", OK),
("F43", "Real email delivered", "Run a subscription against a real SMTP server (local test server).", "Email arrives with the Excel of the full result, to every recipient.", "Unit", "P2", Y, "tests/test_email_delivery_and_schedules.py::test_subscription_email_is_delivered_over_smtp_with_the_excel", OK),
("F43", "Docker scheduler service runs jobs", "Start docker compose; wait for a schedule.", "Job runs once at the right time.", "Manual", "P2", N, "-", TODO),
("F43", "Daylight-saving / timezone", "Schedule a daily 09:00 job across clock changes (London, New York).", "Runs at the intended local time on both sides; a skipped hour still runs once.", "Unit", "P3", Y, "tests/test_email_delivery_and_schedules.py::test_daily_job_keeps_its_local_time_across_a_clock_change, tests/test_email_delivery_and_schedules.py::test_job_inside_the_skipped_hour_still_runs_once_that_day", OK),

# ---------------------------------------------------------------- F44 Email
("F44", "Verification email captured", "Sign up.", "One email with the link.", "Browser", "P2", Y, E2E + "test_account_journeys.py", OK),
("F44", "SMTP failure handled", "Point SMTP at a closed port; send an email and run a job.", "send_email returns a readable error (no crash); the run is recorded as failed.", "Unit", "P2", Y, "tests/test_email_delivery_and_schedules.py::test_send_email_with_the_mail_server_down_returns_an_error, tests/test_email_delivery_and_schedules.py::test_run_with_the_mail_server_down_is_recorded_as_failed", OK),

# ---------------------------------------------------------------- F45 Query instructions
("F45", "Save and read query instructions", "PUT then GET /api/settings/query-instructions.", "Same text returned.", "API", "P2", N, "-", TODO),
("F45", "Instructions applied to answers", "Set 'answer in lakhs'; ask.", "Answer in lakhs.", "Unit", "P2", P, "tests/test_query_sense_hint.py", OK),

# ---------------------------------------------------------------- F46 RAG settings
("F46", "Defaults load", "Load config with no file.", "Defaults used.", "Unit", "P3", Y, "tests/test_rag_config.py", OK),
("F46", "Saving writes the YAML file", "Save new chunk size via API.", "File updated; next search uses it.", "API", "P3", N, "-", TODO),
("F46", "Invalid values rejected", "Save chunk size -1.", "HTTP 400.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F47 Warehouse builder
("F47", "Page opens for a user with no data", "Open /build_warehouse as a new user.", "Page loads; the table list is empty with a hint to add data sources.", "Browser", "P2", Y, E2E + "test_pages_smoke.py::test_page_loads_without_errors[/build_warehouse]", OK),
("F47", "Script generation", "Pick tables; generate script.", "Valid SQL script shown.", "API", "P3", N, "-", TODO),
("F47", "Execution is safe", "Run a generated script.", "Runs only on the warehouse target; confirms first.", "Security", "P2", N, "-", TODO),
("F47", "Table groups, mapping, history", "Create a group, map, view history.", "Saved and listed.", "API", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F48 Security basics
("F48", "Rate limits enforced", "Exceed login and chat limits.", "HTTP 429.", "Security", "P2", N, "-", TODO),
("F48", "No secrets in logs", "Ask a question; read server log.", "No API keys or passwords printed.", "Security", "P1", N, "-", BUG),
("F48", "Company data isolation", "Company B user calls company A resource ids.", "HTTP 403/404 on every endpoint.", "Security", "P1", N, "-", TODO),

# ---------------------------------------------------------------- F49-F53 placeholders
("F49", "Placeholder page opens", "Open analytics, insights, reports pages.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F50", "Placeholder page opens", "Open activity and usage pages.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F51", "Placeholder page opens", "Open workspaces page.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F52", "Placeholder page opens", "Open user management page.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F53", "Placeholder page opens", "Open export pages.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F49", "Real features (when built)", "Write cases once built.", "-", "-", "P3", N, "-", NB),

# ---------------------------------------------------------------- F54 Showcase
("F54", "Showcase pages open", "Open each connection showcase page.", "Page loads without errors.", "Browser", "P3", Y, E2E + "test_pages_smoke.py", OK),
("F54", "Login page logo loads", "Open login page.", "Saarthi mark shown; no missing images.", "Browser", "P3", Y, E2E + "test_pages_smoke.py::test_login_page_images_load", OK),

# ---------------------------------------------------------------- F55 Whole journey
("F55", "Every page opens without errors", "Open all 63 pages as a user with no data.", "No JS error, no HTTP 500.", "Browser", "P1", Y, E2E + "test_pages_smoke.py::test_page_loads_without_errors", OK),
("F55", "Real stack end to end", "PostgreSQL + Qdrant + real model: connect demo data, ask bank questions.", "Question-bank pass rate recorded.", "AI eval", "P1", Y, "eval:all", "Ready - not yet run"),
("F55", "Browser: database connection, document upload, API connector, Settings, LLM Mapping", "Drive each screen in Playwright.", "Each saves and shows the result.", "Browser", "P2", N, "-", TODO),
# ---------------------------------------------------------------- F56 Guardrails
("F56", "Blocked questions never reach the AI", "Turn on a blocking check; ask a question that trips it.", "Refused before the pipeline runs; the stream still closes.", "Unit", "P1", Y, "tests/test_guardrails_pipeline.py::test_blocked_questions_never_reach_the_pipeline, tests/test_guardrails_pipeline.py::test_blocked_question_still_closes_the_stream", OK),
("F56", "Personal data masked in answers and logs", "Answer contains names, phones, PAN numbers.", "Masked in answer, table, insights and logs; unmasked only for allowed roles.", "Security", "P1", Y, "tests/test_guardrails_pipeline.py::test_pii_is_masked_in_answer_table_insights_and_logs, tests/test_guardrails_pipeline.py::test_roles_allowed_to_see_unmasked_values", OK),
("F56", "Outside AI never sees personal data", "Ask with personal data, using an outside model.", "The model gets tokens, the user gets the real values back.", "Security", "P1", Y, "tests/test_guardrails_pipeline.py::test_external_llm_never_sees_pii_but_the_reply_works", OK),
("F56", "Numbers in the answer checked against the data", "Answer states figures not in the result.", "Warned or blocked as the policy says; verified answers get a badge.", "Unit", "P1", Y, "tests/test_guardrails_pipeline.py::test_verified_answer_gets_badge_and_sources, tests/test_guardrails_pipeline.py::test_unverified_figures_warn_by_default, tests/test_guardrails_pipeline.py::test_block_on_failed_fact_check", OK),
("F56", "SQL that changes data is withheld", "Model writes an UPDATE or DELETE.", "Not run; user told.", "Security", "P1", Y, "tests/test_guardrails_pipeline.py::test_write_sql_is_withheld", OK),
("F56", "Guardrail settings are admin-only, versioned and audited", "Non-admin calls the API; admin saves a policy.", "Non-admin refused; each save versioned and audited; provider secrets never returned.", "Security", "P1", Y, "tests/test_guardrails_pipeline.py::test_api_is_admin_only, tests/test_guardrails_pipeline.py::test_policy_save_validation_versioning_and_audit, tests/test_guardrails_pipeline.py::test_provider_secrets_are_encrypted_and_never_returned", OK),
("F56", "Cloud provider down", "Provider times out.", "Falls back or blocks, as 'fail closed' is set.", "Unit", "P2", Y, "tests/test_guardrails_pipeline.py::test_unconnected_provider_falls_back_to_builtin, tests/test_guardrails_pipeline.py::test_fail_closed_blocks_when_provider_is_down", OK),
("F56", "Governance pages in the browser", "Open Guardrails; change a setting; ask a question; see the event.", "Setting saved; event listed.", "Browser", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F57 Security Guardrails
("F57", "Secrets in a question are blocked and not logged", "Ask with an API key in the text.", "Blocked (or redacted if set); key not in logs.", "Security", "P1", Y, "tests/test_security_guardrails.py::test_secret_in_question_is_blocked_and_not_logged, tests/test_security_guardrails.py::test_secret_can_be_redacted_and_the_question_continues", OK),
("F57", "Hidden characters stripped; long questions stopped", "Ask with zero-width characters; ask a very long question.", "Characters removed; long question refused.", "Security", "P2", Y, "tests/test_security_guardrails.py::test_hidden_characters_are_stripped_before_the_pipeline, tests/test_security_guardrails.py::test_token_limit_blocks_long_questions", OK),
("F57", "Banned words in question and answer", "Set banned words; ask and answer with them.", "Handled as the mode says.", "Unit", "P2", Y, "tests/test_security_guardrails.py::test_banned_substrings_in_question_and_answer", OK),
("F57", "Usage counted per check", "Run checks.", "Token use recorded per check and stage.", "Unit", "P3", Y, "tests/test_security_guardrails.py::test_usage_is_metered_per_check", OK),

# ---------------------------------------------------------------- F58 Evaluators
("F58", "Dataset, suite and run end to end", "Create a dataset and suite; run it.", "Run finishes with a pass rate; errors not counted as passes.", "API", "P2", Y, "tests/test_evaluators.py::test_dataset_suite_and_run_end_to_end, tests/test_evaluators.py::test_summarise_run_pass_rate_excludes_errors", OK),
("F58", "Only admins; no switching company", "Non-admin calls the API; admin passes another company.", "Refused both times.", "Security", "P1", Y, "tests/test_evaluators.py::test_non_admin_is_refused, tests/test_evaluators.py::test_admin_cannot_switch_company", OK),
("F58", "Custom rules cannot run unsafe code", "Save a rule with __import__ or similar.", "Refused.", "Security", "P1", Y, "tests/test_evaluators.py::test_expression_sandbox_rejects_unsafe_code", OK),
("F58", "Compare runs and CI token", "Compare two runs; trigger a run with a CI token.", "Regressions marked; CI run accepted only with a valid token.", "API", "P2", Y, "tests/test_evaluators.py::test_compare_marks_regressions_and_improvements, tests/test_evaluators.py::test_ci_token_flow", OK),
("F58", "Run a suite with a real model", "Run a suite on the demo data with a real model.", "Pass rate recorded.", "AI eval", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F59 MCP connectors
("F59", "Save a connector and keep tool choices", "Add an MCP server; untick a tool; sync again.", "Choice kept after sync.", "API", "P2", Y, "tests/test_gateway.py::test_connector_save_and_sync_keep_tool_choices", OK),
("F59", "Disabled tools cannot be called", "Call a tool the admin turned off.", "Refused.", "Security", "P1", Y, "tests/test_gateway.py::test_call_tool_refuses_disabled_tools", OK),
("F59", "Internal addresses blocked", "Add an MCP server at 127.0.0.1 or 169.254.169.254.", "Refused.", "Security", "P1", Y, "tests/test_gateway.py::test_ssrf_guard_blocks_internal_mcp_urls", OK),
("F59", "Router answers with an MCP tool", "Ask a question an MCP tool answers (fake model).", "Tool called; data in the answer.", "Unit", "P2", Y, "tests/test_gateway.py::test_router_api_track_calls_an_mcp_server_tool", OK),
("F59", "A real outside MCP server", "Connect a real MCP server and ask.", "Answer uses its tool.", "Manual", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F60 ZIP / SharePoint import
("F60", "ZIP import", "Upload a ZIP with supported and unsupported files; a ZIP with none; a non-ZIP.", "Supported files extracted and the rest reported; empty or non-ZIP refused.", "API", "P2", Y, "tests/test_files_import_and_processing.py::test_zip_extracts_supported_files_and_reports_the_rest, tests/test_files_import_and_processing.py::test_zip_with_nothing_supported_is_rejected, tests/test_files_import_and_processing.py::test_non_zip_upload_is_rejected", OK),
("F60", "File type found from content", "Upload mislabeled files (a spreadsheet named .pdf).", "Sent to the right engine.", "Unit", "P2", Y, "tests/test_files_import_and_processing.py::test_detection_by_content, tests/test_files_import_and_processing.py::test_mislabeled_spreadsheet_goes_to_excel_engine, tests/test_files_import_and_processing.py::test_mislabeled_pdf_is_renamed_before_rag_loading", OK),
("F60", "SharePoint import (mocked)", "Pick SharePoint files; send a bad id or state.", "Selected files saved; bad input refused.", "API", "P2", Y, "tests/test_files_import_and_processing.py::test_sharepoint_import_saves_selected_files, tests/test_files_import_and_processing.py::test_sharepoint_rejects_malformed_ids, tests/test_files_import_and_processing.py::test_callback_rejects_unknown_state", OK),
("F60", "Real SharePoint sign-in", "Sign in to a real SharePoint site and import.", "Files arrive.", "Manual", "P3", N, "-", TODO),

# ---------------------------------------------------------------- F61 Visual pane
("F61", "Right view first for the question", "Ask share, ranking, relationship and trend questions.", "Donut, ranking, scatter and trend views first.", "Unit", "P2", Y, "tests/test_visual_bundle.py::test_share_question_puts_donut_first, tests/test_visual_bundle.py::test_rank_question_puts_ranking_first, tests/test_visual_bundle.py::test_relationship_question_gets_scatter_with_fixed_measures", OK),
("F61", "Rows are private; filtered export", "Read another user's rows; export a filtered selection.", "Refused; export has only the selected rows and the filters.", "Security", "P1", Y, "tests/test_visual_bundle.py::test_rows_endpoint_is_private, tests/test_visual_bundle.py::test_filtered_export_contains_only_selected_rows_and_filters", OK),
("F61", "No personal data in the chart bundle", "Build the bundle for a table with personal data.", "Bundle holds no cell values.", "Security", "P1", Y, "tests/test_visual_bundle.py::test_bundle_holds_no_cell_values", OK),
("F61", "Visual pane in the browser", "Open the pane; switch view; export filtered rows.", "Views switch; file downloads.", "Browser", "P2", N, "-", TODO),

# ---------------------------------------------------------------- F62 Theme
("F62", "Switch theme and keep it", "Settings > Appearance: Light; open other pages and the sign-in page; switch back.", "Light kept everywhere, including the sign-in page; Dark kept after switching back.", "Browser", "P3", Y, E2E + "test_subscription_and_theme.py::test_light_theme_is_kept_on_every_page_and_the_sign_in_page", OK),

# ---------------------------------------------------------------- F63 Safe first start
("F63", "Two processes start together on an empty server", "Start web and scheduler at once on an empty Postgres.", "Both start; databases and tables created once.", "Integration", "P3", Y, "tests/test_db_bootstrap_concurrency.py", OK),
]
