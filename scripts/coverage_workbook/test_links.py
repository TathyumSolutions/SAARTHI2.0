"""Which test verifies each case, by (feature id, scenario) as written in
testcases.py. A case with several tests becomes one row per test in the
workbook, so every row names exactly one test.

Values:
  "tests/file.py::test_name"   one pytest test (parametrised variants count together)
  "tests/file.py"              every test in that file, one row each
  "eval:<ids>"                 question-bank run (needs a real AI model)
  "manual:<why>"               checked by hand; the run marks it C with this reason
"""

A = "tests/test_accounts_and_companies.py::"
S = "tests/test_sharing_and_connections.py::"
DP = "tests/test_database_processing.py::"
SD = "tests/test_spreadsheets_and_documents.py::"
AC = "tests/test_api_connectors.py::"
CG = "tests/test_chats_steps_and_gateway.py::"
SM = "tests/test_settings_models_and_logs.py::"
W = "tests/test_warehouse.py::"
AP = "tests/test_answer_pipeline.py::"
LLM = "tests/llm/test_real_model.py::"
MJ = "tests/e2e/test_more_journeys.py::"
AJ = "tests/e2e/test_account_journeys.py::"
CJ = "tests/e2e/test_chat_journeys.py::"
CR = "tests/test_chat_session_resources.py::"
SF = "tests/test_single_figure_and_counting.py::"
CH = "tests/test_chart_readability_and_export.py::"
QH = "tests/test_query_sense_hint.py::"
SMOKE = "tests/e2e/test_pages_smoke.py::test_page_loads_without_errors"

LINKS = {
    # F01-F04 accounts
    ("F01", "Super admin creates a company"): [A + "test_super_admin_creates_a_company"],
    ("F01", "Non-super-admin cannot create a company"): [A + "test_non_super_admin_cannot_create_a_company"],
    ("F01", "Duplicate company code refused"): [A + "test_duplicate_company_code_is_refused"],
    ("F01", "First admin email becomes admin at sign-up"): [A + "test_first_admin_email_becomes_admin_at_sign_up"],
    ("F02", "Expired verification token"): [A + "test_expired_verification_link_is_refused"],
    ("F02", "Resend verification email"): [A + "test_resend_verification_sends_a_new_working_link",
                                           A + "test_resend_for_unknown_email_does_not_reveal_it"],
    ("F02", "Weak password refused"): [A + "test_weak_password_is_accepted_today"],
    ("F02", "Log in before verifying is refused"): [AJ + "test_individual_sign_up_needs_email_verification"],
    ("F03", "Rejected or pending account cannot log in"): [AJ + "test_company_admin_approves_a_new_colleague"],
    ("F03", "Token stops working after server restart / expiry"): [A + "test_token_stops_working_after_restart_or_expiry"],
    ("F03", "Login rate limit"): [A + "test_login_rate_limit_returns_429_on_the_11th_try"],
    ("F04", "Admin rejects a colleague"): [A + "test_admin_rejects_a_colleague"],
    ("F04", "Non-admin cannot approve via API"): [A + "test_non_admin_cannot_approve_or_reject"],
    ("F04", "Approve / reject writes an audit row"): [A + "test_approve_and_reject_each_write_one_audit_row"],
    # F05 sharing
    ("F05", "Revoke a grant"): [S + "test_revoke_a_grant"],
    ("F05", "Share a database, document, API and model"): [S + "test_share_a_database_document_api_and_model"],
    ("F05", "Chat only uses granted sources"): [S + "test_chat_only_uses_granted_sources"],
    ("F05", "Bulk grant to several users"): [S + "test_bulk_grant_to_several_users"],
    ("F05", "Admin of another company cannot grant"): [S + "test_admin_of_another_company_cannot_grant"],
    ("F05", "Normal user cannot grant"): [S + "test_normal_user_cannot_grant"],
    # F06 budget
    ("F06", "Daily budget stops further AI calls"): [SM + "test_daily_budget_stops_further_ai_calls"],
    ("F06", "Spend is recorded per model configuration"): [SM + "test_spend_is_recorded_per_model_configuration"],
    # F07 connections
    ("F07", "Create and test a PostgreSQL connection"): [S + "test_create_and_test_a_postgresql_connection"],
    ("F07", "Wrong password gives a clear test failure"): [S + "test_wrong_password_gives_a_clear_test_failure"],
    ("F07", "Edit and delete a connection"): [S + "test_edit_and_delete_a_connection"],
    ("F07", "Only creator or company admin may edit/delete"): [S + "test_only_creator_or_company_admin_may_edit_or_delete",
                                                               S + "test_another_user_cannot_test_your_connection"],
    ("F07", "Password not returned to the browser"): [S + "test_password_is_not_returned_to_the_browser"],
    # F08 / F09 processing
    ("F08", "Process writes descriptions"): [DP + "test_process_writes_descriptions"],
    ("F08", "Read-only database is skipped gracefully"): [DP + "test_read_only_database_is_skipped_gracefully"],
    ("F08", "AI error returns HTTP 502"): [DP + "test_unreachable_database_returns_502_and_is_not_processed",
                                          DP + "test_ai_error_does_not_mark_the_connection_processed"],
    ("F08", "All users with access get refreshed"): [DP + "test_all_users_with_access_get_refreshed"],
    ("F09", "Unsupported database type tells the user"): [DP + "test_unsupported_database_type_tells_the_user"],
    # F10 / F11 files
    ("F10", "Re-upload replaces the file"): [SD + "test_reupload_replaces_the_file_and_keeps_sharing"],
    ("F10", "Delete a spreadsheet"): [SD + "test_delete_a_spreadsheet"],
    ("F10", "CSV in UTF-16 / Windows-1252"): [SD + "test_csv_in_utf16_or_windows_1252_is_read_correctly"],
    ("F10", "Merged cells, empty sheets, password-protected files"): [
        SD + "test_merged_header_cells_and_empty_sheet", SD + "test_password_protected_workbook_gives_a_clear_message"],
    ("F10", "Very large file"): ["tests/test_scale_and_outside_services.py::test_a_200000_row_upload_is_stored_and_queryable"],
    ("F11", "Upload and process a PDF / Word file"): [SD + "test_upload_and_process_a_pdf_or_word_file"],
    ("F11", "Delete removes the indexed pieces"): [SD + "test_delete_removes_the_indexed_pieces"],
    ("F11", "Re-process replaces old pieces"): [SD + "test_reprocess_replaces_old_pieces"],
    ("F11", "Unsupported type and size limit"): [SD + "test_unsupported_type_and_size_limit_are_refused"],
    ("F11", "View/download only with permission"): [SD + "test_view_and_download_only_with_permission"],
    # F12 APIs
    ("F12", "Register, test and delete a REST API"): [AC + "test_register_test_and_delete_a_rest_api"],
    ("F12", "Token encrypted at rest"): [AC + "test_token_is_encrypted_at_rest"],
    ("F12", "Internal addresses blocked (SSRF)"): [AC + "test_internal_addresses_are_blocked"],
    ("F12", "Only the owner can delete"): [AC + "test_only_the_owner_or_company_admin_can_delete",
                                          AC + "test_admin_of_another_company_cannot_delete_your_api",
                                          AC + "test_another_user_cannot_overwrite_your_api_by_reusing_its_name"],
    ("F12", "API belongs to the creator's company"): [AC + "test_a_colleague_cannot_overwrite_your_api_but_an_admin_can",
                                                      AC + "test_two_companies_can_use_the_same_api_name",
                                                      AC + "test_chat_only_offers_and_calls_your_companys_api"],
    # F13 / F14
    ("F13", "Attached file stays private to that chat"): [CR + "test_only_the_uploader_in_the_same_chat_can_see_attachments",
                                                          CR + "test_attachments_can_never_be_granted_through_resource_mapping"],
    ("F13", "Deleting the chat deletes its files"): [CR + "test_deleting_the_chat_deletes_its_attachments_and_their_data"],
    ("F13", "Several and large files at once"): [MJ + "test_several_and_large_files_attached_at_once"],
    ("F14", "Lists own + shared sources only"): ["tests/e2e/test_data_journeys.py::test_admin_shares_a_spreadsheet_with_one_colleague"],
    ("F14", "Edit a source description"): [SM + "test_edit_a_source_description"],
    ("F14", "Details popup opens in reasonable time"): ["tests/test_scale_and_outside_services.py::test_details_popup_uses_the_saved_schema_not_a_live_scan"],
    ("F14", "Filters and search"): [MJ + "test_data_sources_filters_and_search"],
    # F15-F22 answering
    ("F15", "No source covers the question"): [LLM + "test_no_source_covers_the_question"],
    ("F16", "SQL writer produces valid SQL"): ["eval:category=1,2,3"],
    ("F16", "Retry on SQL error"): [AP + "test_retry_on_sql_error"],
    ("F16", "Result formatter and insight writer"): [AP + "test_result_formatter_picks_kpi_or_table"],
    ("F16", "Read-only: no data changes"): [AP + "test_read_only_no_data_changes"],
    ("F16", "Counting questions answered plainly"): [SF + "test_final_answer_for_single_figure_is_the_value",
                                                     SF + "test_summarize_single_row"],
    ("F17", "Plan runs filters, group-by, sums, top-N, sort"): [AP + "test_plan_runs_filters_group_by_sums_top_n_and_sort"],
    ("F17", "Invented column name handled"): [AP + "test_invented_column_name_is_handled",
                                             AP + "test_invented_column_from_the_ai_gives_an_answer_not_a_crash"],
    ("F18", "Only documents the user may see are searched"): [AP + "test_only_documents_the_user_may_see_are_searched"],
    ("F18", "Not found in documents"): ["eval:LEN-T2,LEN-A1,MFG-T2,MFG-A1"],
    ("F20", "General service answer path"): [AP + "test_general_service_answer_path"],
    ("F21", "Sources reported for combined answers"): [AP + "test_combined_answer_reports_every_source"],
    ("F22", "Business term mapped before SQL"): [AP + "test_business_term_is_mapped_before_sql"],
    ("F22", "Unknown term"): [LLM + "test_unknown_business_term_is_asked_about_or_assumed"],
    # F24-F27 chat
    ("F24", "Steps appear in order"): [CG + "test_steps_arrive_in_pipeline_order_then_finish",
                                       CG + "test_parallel_tracks_finish_only_after_the_last_track"],
    ("F24", "Steps not lost with several workers"): [CG + "test_steps_are_not_lost_with_several_workers",
                                                     CG + "test_steps_reach_a_browser_on_another_server_process"],
    ("F24", "Steps shown in the chat"): [CJ + "test_question_shows_answer_chart_and_downloads_all_rows"],
    ("F25", "Readable bar chart"): [CH + "test_many_categories_chart_only_top_5_sorted_descending",
                                    CH + "test_bar_chart_is_single_color_with_titles_and_no_legend",
                                    CH + "test_long_labels_are_shortened_and_go_horizontal"],
    ("F25", "Pie and line charts"): [MJ + "test_pie_and_line_charts"],
    ("F26", "Another user cannot download your export"): [CG + "test_another_user_cannot_download_your_export"],
    ("F26", "Exports cleaned after 7 days"): [CH + "test_expired_exports_are_pruned"],
    ("F27", "Rename and delete a chat"): [CG + "test_rename_and_delete_a_chat"],
    ("F27", "User A cannot read user B's chats"): [CG + "test_user_a_cannot_read_user_b_chats"],
    ("F29", "Suggestions endpoint returns questions"): [CG + "test_suggestions_endpoint_returns_questions",
                                                        CG + "test_suggestions_use_your_questions_and_data_never_a_colleagues"],
    ("F31", "Distinct counting and category words"): [SF + "test_plan_schema_allows_count_distinct",
                                                      SF + "test_validate_plan_keeps_count_distinct_and_filters",
                                                      SF + "test_category_values_are_distinct_and_only_for_dimensions"],
    ("F32", "Real Ollama run"): ["eval:all"],
    ("F33", "Errors and missing query"): [CG + "test_gateway_errors_and_missing_query"],
    ("F33", "Rate limit 20 per minute"): [CG + "test_gateway_rate_limit_is_20_per_minute"],
    ("F35", "Saved SQL fails after schema change"): [AP + "test_saved_sql_that_fails_after_a_schema_change_falls_back_to_a_fresh_answer"],
    ("F36", "Custom instructions applied"): [QH + "test_system_instructions_reach_the_prompt"],
    ("F37", "Create, edit, delete a model"): [SM + "test_create_edit_and_delete_a_model"],
    ("F37", "Global default, validate, benchmark"): [SM + "test_global_default_selection_is_used_when_no_model_is_named"],
    ("F38", "Auto-fill and recommendations"): [SM + "test_auto_fill_and_recommendations_give_every_step_a_model",
                                              SM + "test_auto_fill_without_signing_in_is_refused"],
    ("F39", "User without a grant cannot use the model"): [SM + "test_user_without_a_grant_cannot_use_the_company_model"],
    ("F40", "Admin sees company, user sees own"): [SM + "test_query_logs_admin_sees_company_user_sees_own"],
    ("F40", "Filters"): [MJ + "test_query_logs_filters"],
    ("F41", "Each AI call logged with tokens and cost"): [SM + "test_each_ai_call_is_logged_with_tokens_and_cost"],
    ("F41", "Summary totals"): [SM + "test_ai_call_summary_totals_equal_the_rows"],
    ("F42", "Important actions write one audit row"): [SM + "test_important_actions_write_one_audit_row_each"],
    ("F43", "Docker scheduler service runs jobs"): ["tests/test_alerts_and_subscriptions.py::test_scheduler_loop_keeps_running_jobs_each_minute"],
    ("F44", "Verification email captured"): [AJ + "test_individual_sign_up_needs_email_verification"],
    ("F45", "Save and read query instructions"): [SM + "test_save_and_read_query_instructions"],
    ("F45", "Instructions applied to answers"): [QH + "test_system_instructions_reach_the_prompt",
                                                 QH + "test_execute_threads_state_feedback_context_into_the_prompt"],
    ("F46", "Saving writes the YAML file"): [SM + "test_saving_writes_the_yaml_file"],
    ("F46", "Invalid values rejected"): [SM + "test_invalid_document_search_values_are_rejected",
                                         SM + "test_normal_user_cannot_change_the_shared_document_search_settings"],
    ("F47", "Script generation"): [W + "test_script_generation",
                                   W + "test_another_user_cannot_generate_with_your_warehouse_target"],
    ("F47", "Execution is safe"): [W + "test_execution_is_safe",
                                   W + "test_only_an_unchanged_generated_script_can_be_executed"],
    ("F47", "Table groups, mapping, history"): [W + "test_table_groups_mapping_and_history", W + "test_load_history_is_listed"],
    ("F48", "Rate limits enforced"): [SM + "test_chat_rate_limit_returns_429"],
    ("F48", "No secrets in logs"): [SM + "test_no_secrets_in_logs"],
    ("F48", "Company data isolation"): [SM + "test_company_data_isolation"],
    ("F49", "Placeholder page opens"): [SMOKE],
    ("F50", "Placeholder page opens"): [SMOKE],
    ("F51", "Placeholder page opens"): [SMOKE],
    ("F52", "Placeholder page opens"): [SMOKE],
    ("F53", "Placeholder page opens"): [SMOKE],
    ("F54", "Showcase pages open"): [SMOKE],
    ("F55", "Browser: database connection, document upload, API connector, Settings, LLM Mapping"): [
        MJ + "test_screen_database_connection", MJ + "test_screen_document_upload", MJ + "test_screen_api_connector",
        MJ + "test_screen_settings_query_instructions", MJ + "test_screen_llm_mapping"],
    ("F56", "Governance pages in the browser"): [MJ + "test_guardrails_setting_is_saved"],
    ("F49", "Real features (when built)"): ["manual:the feature is not built yet - only a placeholder page exists"],
    ("F58", "Run a suite with a real model"): ["tests/llm/test_real_evaluator_suite.py::test_a_suite_runs_with_a_real_model"],
    ("F59", "A real outside MCP server"): ["tests/test_scale_and_outside_services.py::test_an_outside_mcp_server_is_connected_and_its_tool_called"],
    ("F60", "Real SharePoint sign-in"): ["manual:needs a real Microsoft 365 account and SharePoint site"],
    ("F61", "Visual pane in the browser"): [MJ + "test_visual_pane_switch_view_and_export"],
    ("F21", "Tables joined on shared values"): ["tests/test_result_combiner.py"],
}
