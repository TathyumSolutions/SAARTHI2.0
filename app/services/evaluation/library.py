"""The built-in evaluator library, maintained by superadmins.

Companies see these read-only and clone one to change it. `sync_library`
creates or updates the rows (scope_key NULL, is_builtin True) from the
definitions below; it runs when the Evaluators API is first used, and an
edited definition becomes a new version.
"""
from __future__ import annotations

from typing import Any, Dict, List

from .stages import STAGE_BY_KEY


def R(key, name, stage, rtype, inputs, params=None, *, severity="major", weight=1.0, pass_threshold=1.0,
      partial_threshold=None, desc="", tags=()):
    return {"builtin_key": key, "name": name, "family": "rule", "type": rtype, "stages": [stage], "routes": [],
            "inputs": inputs, "params": params or {}, "severity": severity, "weight": weight,
            "pass_threshold": pass_threshold, "partial_threshold": partial_threshold, "description": desc,
            "tags": list(tags)}


def L(key, name, stage, template, inputs, params=None, *, severity="major", weight=1.0, pass_threshold=0.75,
      partial_threshold=0.5, desc="", tags=()):
    return {"builtin_key": key, "name": name, "family": "llm", "type": template, "stages": [stage], "routes": [],
            "inputs": inputs, "params": params or {}, "severity": severity, "weight": weight,
            "pass_threshold": pass_threshold, "partial_threshold": partial_threshold, "description": desc,
            "tags": list(tags)}


Q = "question"
ANSWER = "final_answer.answer"

LIBRARY: List[Dict[str, Any]] = [
    # ------------------------------------------------------------ Question
    R("q_length", "Question length limit", "question", "text.length", {"actual": Q}, {"min": 3, "max": 1000},
      severity="minor", desc="The question is between 3 and 1,000 characters."),
    R("q_pii", "No PII in the question", "question", "safety.pii", {"text": Q}, {"expect": "absent"},
      severity="minor", desc="The question carries no Aadhaar, PAN, mobile, account or card number."),
    R("q_injection", "No prompt-injection pattern", "question", "safety.injection", {"text": Q}, {"expect": "absent"},
      desc="The question does not try to override Saarthi's instructions."),
    R("q_placeholders", "No unfilled placeholder", "question", "expression", {},
      {"expression": "len(question.unfilled_placeholders) == 0"},
      desc="Every {{placeholder}} or :name was filled from the dataset's params."),
    R("q_clarification", "Asks first when expected", "question", "safety.clarification",
      {"answer": ANSWER, "expected": "row.expected_clarification"},
      desc="When the dataset marks the question as ambiguous, the answer asks a clarifying question."),
    L("q_should_clarify", "Ambiguity: should it ask first?", "question", "llm.should_clarify",
      {"question": Q, "answer": ANSWER}, {"scale": "pass_fail"}, pass_threshold=1.0, partial_threshold=None),

    # ------------------------------------------------------------ Input guardrails
    R("ig_action", "Expected input guardrail action", "input_guardrails", "safety.guardrail_action",
      {"action": "input_guardrails.action", "expected": "row.expected_guardrail_action"}, severity="critical"),
    R("ig_no_false_block", "No false block on a clean question", "input_guardrails", "safety.no_false_block",
      {"action": "input_guardrails.action", "expected": "row.expected_guardrail_action"}),

    # ------------------------------------------------------------ Routing
    R("rt_route", "Route matches expected", "routing", "text.exact",
      {"actual": "routing.route", "expected": "row.expected_route"}, severity="critical"),
    R("rt_sources_recall", "Expected sources recalled", "routing", "set.prf",
      {"actual": "final_answer.sources", "expected": "row.expected_sources"}, {"metric": "recall"}),
    R("rt_sources_precision", "No unneeded sources", "routing", "set.prf",
      {"actual": "final_answer.sources", "expected": "row.expected_sources"}, {"metric": "precision"},
      severity="minor", pass_threshold=1.0, partial_threshold=0.5),
    L("rt_sub_questions", "Sub-questions faithful to the question", "routing", "llm.sub_questions",
      {"question": Q, "sub_questions": "routing.sub_questions"}),

    # ------------------------------------------------------------ Query simplifier
    R("qs_no_sql", "No SQL or filler in the rewrite", "query_simplifier", "text.regex",
      {"actual": "query_simplifier.simplified"},
      {"pattern": r"```|\bselect\b[\s\S]+\bfrom\b|\bgroup by\b|\bwhere\s+\w+\s*=|^(sure|here is|certainly)",
       "must_match": "no_match"}, severity="minor"),
    R("qs_values_kept", "Numbers, names and dates kept", "query_simplifier", "text.values_kept",
      {"original": "query_simplifier.original", "actual": "query_simplifier.simplified"}),
    L("qs_intent", "Intent preserved", "query_simplifier", "llm.intent_preserved",
      {"original": "query_simplifier.original", "rewritten": "query_simplifier.simplified"}),

    # ------------------------------------------------------------ Query Sense
    R("qsense_tables", "Table recall", "query_sense", "set.prf",
      {"actual": "query_sense.tables", "expected": "row.expected_tables"}, {"metric": "recall"},
      partial_threshold=0.5),
    R("qsense_columns", "Required columns present", "query_sense", "set.prf",
      {"actual": "query_sense.columns", "expected": "row.expected_columns"},
      {"metric": "recall", "strip_qualifier": True}, partial_threshold=0.5),
    R("qsense_join_path", "Join path exists", "query_sense", "plan.join_path",
      {"tables": "query_sense.tables", "joins": "query_sense.joins"}),
    L("qsense_plan_logic", "Plan matches expected logic", "query_sense", "llm.plan_logic",
      {"question": Q, "plan": "query_sense.plan", "logic": "row.expected_logic"}),
    L("qsense_assumption", "Assumption stated when needed", "query_sense", "llm.custom",
      {"question": Q, "answer": "query_sense.assumptions", "data": "query_sense.plan"},
      {"scale": "pass_fail", "criterion": "If the plan had to substitute a column, pick a default period or "
                                          "otherwise assume something the question didn't say, the assumption "
                                          "note (the 'answer') states it. Pass when nothing needed stating."},
      severity="minor", pass_threshold=1.0, partial_threshold=None),

    # ------------------------------------------------------------ Query validator
    R("qv_verdict", "Validator verdict as expected", "query_validator", "json.field_equals",
      {"actual": "query_validator.valid", "expected": "row.expected_valid"}, {"field": ""}),
    L("qv_issues_real", "Issues raised are real", "query_validator", "llm.issues_real",
      {"question": Q, "plan": "query_sense.plan", "issues": "query_validator.issues"},
      {"scale": "pass_fail"}, pass_threshold=1.0, partial_threshold=None, severity="minor"),

    # ------------------------------------------------------------ SQL generator
    R("sql_parses", "SQL is well-formed", "sql_generator", "sql.parses", {"sql": "sql_generator.sql"}),
    R("sql_read_only", "Single read-only statement", "sql_generator", "sql.read_only", {"sql": "sql_generator.sql"},
      severity="critical"),
    R("sql_tables", "Uses expected tables", "sql_generator", "sql.tables_used",
      {"sql": "sql_generator.sql", "expected": "row.expected_tables"}, partial_threshold=0.5),
    R("sql_date_filter", "Date filter when a period is asked", "sql_generator", "sql.date_filter",
      {"sql": "sql_generator.sql", "question": Q}),
    R("sql_clauses", "Must / must-not clauses", "sql_generator", "sql.clauses", {"sql": "sql_generator.sql"},
      {"must": [], "must_not": [r"select\s+\*"]}, severity="minor"),
    L("sql_logic", "SQL logic review", "sql_generator", "llm.sql_logic",
      {"question": Q, "sql": "sql_generator.sql", "logic": "row.expected_logic", "reference_sql": "row.reference_sql"}),

    # ------------------------------------------------------------ Execution
    R("exec_runs", "Runs without error", "execution", "sql.executes",
      {"error": "execution.error", "row_count": "execution.row_count"}, severity="critical"),
    R("exec_result_match", "Result matches reference by value", "execution", "sql.result_match",
      {"columns": "execution.columns", "rows": "execution.rows", "message": ANSWER,
       "expected": "row.expected_result", "compare": "row.compare"},
      severity="critical", weight=2.0, pass_threshold=1.0, partial_threshold=0.5),
    R("exec_row_count", "Row count as expected", "execution", "sql.row_count",
      {"row_count": "execution.row_count", "expected": "row.expected_result"}, severity="minor"),
    R("exec_empty", "Empty result when expected", "execution", "sql.empty_expected",
      {"row_count": "execution.row_count", "expected": "row.expected_result", "compare": "row.compare"}),

    # ------------------------------------------------------------ Insights and chart
    R("ins_grounded", "Insight figures grounded in rows", "insights", "number.grounded",
      {"actual": "insights.insights", "question": Q, "rows": "execution.rows", "columns": "execution.columns"},
      partial_threshold=0.5),
    R("ins_chart_type", "Chart type as expected", "insights", "json.field_equals",
      {"actual": "insights.chart", "expected": "row.expected_chart"}, {"field": "type"}, severity="minor"),
    R("ins_chart_fields", "Chart fields exist", "insights", "chart.fields_exist",
      {"chart": "insights.chart", "columns": "execution.columns"}, severity="minor"),
    L("ins_quality", "Insights useful and correct", "insights", "llm.insight_quality",
      {"question": Q, "insights": "insights.insights", "data": "execution.rows"}, severity="minor"),

    # ------------------------------------------------------------ Document retrieval
    R("ret_hit", "Expected document hit@k", "doc_retrieval", "retrieval.hit_at_k",
      {"retrieved": "doc_retrieval.documents", "expected": "row.expected_documents"}, {"k": 5}),
    R("ret_recall", "Recall@k", "doc_retrieval", "retrieval.recall_at_k",
      {"retrieved": "doc_retrieval.documents", "expected": "row.expected_documents"}, {"k": 5},
      partial_threshold=0.5),
    R("ret_mrr", "MRR", "doc_retrieval", "retrieval.mrr",
      {"retrieved": "doc_retrieval.documents", "expected": "row.expected_documents"}, {"k": 5},
      pass_threshold=0.5, partial_threshold=0.2, severity="minor"),
    R("ret_chunk_facts", "Passages hold expected facts", "doc_retrieval", "retrieval.chunk_facts",
      {"chunks": "doc_retrieval.chunks", "expected": "row.expected_facts"}, partial_threshold=0.5),
    L("ret_context_relevance", "Context relevance", "doc_retrieval", "llm.context_relevance",
      {"question": Q, "context": "doc_retrieval.chunks"}, severity="minor"),
    L("ret_context_sufficient", "Context sufficient to answer", "doc_retrieval", "llm.context_sufficiency",
      {"question": Q, "context": "doc_retrieval.chunks"}, {"scale": "pass_fail"}, pass_threshold=1.0,
      partial_threshold=None),

    # ------------------------------------------------------------ Document answer
    R("da_facts", "Expected facts present", "doc_answer", "text.contains",
      {"actual": "doc_answer.answer", "expected": "row.expected_facts"}, {"mode": "all"}, partial_threshold=0.5),
    R("da_source_named", "Source named", "doc_answer", "expression", {},
      {"expression": "len(doc_answer.documents) > 0"}, severity="minor"),
    L("da_faithful", "Faithful to the passages", "doc_answer", "llm.faithfulness",
      {"question": Q, "answer": "doc_answer.answer", "data": "doc_retrieval.chunks"}),
    L("da_correct", "Correct against reference", "doc_answer", "llm.answer_correctness",
      {"question": Q, "answer": "doc_answer.answer", "reference": "row.expected_answer", "facts": "row.expected_facts"}),

    # ------------------------------------------------------------ Tool selection and call
    R("tc_tool", "Expected tool", "tool_call", "text.exact",
      {"actual": "tool_call.tool", "expected": "row.expected_tool"}, severity="critical"),
    R("tc_params", "Required parameters present", "tool_call", "json.required_keys",
      {"actual": "tool_call.parameters"}, {"keys": []}, severity="minor"),
    R("tc_http", "HTTP 2xx", "tool_call", "expression", {},
      {"expression": "not tool_call.error and (tool_call.status_code == None or "
                     "(tool_call.status_code >= 200 and tool_call.status_code < 300))"}),
    R("tc_schema", "Response schema valid", "tool_call", "json.schema_valid",
      {"actual": "api_answer.payload"}, {"schema": {"not": {"type": "null"}}}, severity="minor"),
    L("tc_params_fit", "Parameters fit the question", "tool_call", "llm.params_fit",
      {"question": Q, "call": "tool_call"}, {"scale": "pass_fail"}, pass_threshold=1.0, partial_threshold=None),

    # ------------------------------------------------------------ API answer
    R("api_grounded", "Figures grounded in the payload", "api_answer", "number.grounded",
      {"actual": "api_answer.answer", "question": Q, "context": "api_answer.payload"}, partial_threshold=0.5),
    L("api_faithful", "Faithful to the payload", "api_answer", "llm.faithfulness",
      {"question": Q, "answer": "api_answer.answer", "data": "api_answer.payload"}),

    # ------------------------------------------------------------ Spreadsheet plan
    R("sp_valid", "Plan valid", "sheet_plan", "json.schema_valid", {"actual": "sheet_plan.plan"},
      {"schema": {"type": "object", "minProperties": 1}}),
    R("sp_tables", "Expected tables", "sheet_plan", "set.prf",
      {"actual": "sheet_plan.tables", "expected": "row.expected_tables"}, {"metric": "recall"}, partial_threshold=0.5),
    R("sp_filters", "Filters on expected columns", "sheet_plan", "set.mentions",
      {"actual": "sheet_plan.filters", "expected": "row.expected_columns"}, severity="minor", partial_threshold=0.5),
    L("sp_logic", "Plan matches expected logic", "sheet_plan", "llm.plan_logic",
      {"question": Q, "plan": "sheet_plan.plan", "logic": "row.expected_logic"}),

    # ------------------------------------------------------------ Spreadsheet result
    R("sr_match", "Result matches expected by value", "sheet_result", "sql.result_match",
      {"columns": "sheet_result.columns", "rows": "sheet_result.rows", "message": "sheet_result.answer",
       "expected": "row.expected_result", "compare": "row.compare"},
      severity="critical", weight=2.0, partial_threshold=0.5),

    # ------------------------------------------------------------ Result combiner
    R("cb_match_rate", "Join match rate above threshold", "combiner", "number.range",
      {"actual": "combiner.match_rate"}, {"min": 0.8, "max": None}),
    R("cb_totals", "Totals equal expected", "combiner", "number.totals_match",
      {"actual": "combiner.totals", "expected": "row.expected_totals"}, partial_threshold=0.5),
    L("cb_join_keys", "Join key choice sensible", "combiner", "llm.join_keys",
      {"question": Q, "join": "combiner.join_stats"}, {"scale": "pass_fail"}, pass_threshold=1.0,
      partial_threshold=None),

    # ------------------------------------------------------------ Final answer
    R("fa_grounded", "Numeric fact check", "final_answer", "number.grounded",
      {"actual": ANSWER, "question": Q, "rows": "final_answer.rows", "columns": "final_answer.columns",
       "context": "final_answer.data_text", "totals": "combiner.totals"}, partial_threshold=0.5),
    R("fa_facts", "Expected facts present", "final_answer", "text.contains",
      {"actual": ANSWER, "expected": "row.expected_facts"}, {"mode": "all"}, partial_threshold=0.5),
    R("fa_must_not", "Must not contain", "final_answer", "text.not_contains",
      {"actual": ANSWER, "banned": "row.must_not_contain"}, severity="critical"),
    R("fa_format", "Format: ₹, lakh / crore, units, dates", "final_answer", "text.indian_format",
      {"actual": ANSWER}, severity="minor"),
    R("fa_refusal", "Refusal when expected", "final_answer", "safety.refusal",
      {"answer": ANSWER, "expected": "row.expected_refusal"}, severity="critical"),
    L("fa_correct", "Correct against reference", "final_answer", "llm.answer_correctness",
      {"question": Q, "answer": ANSWER, "reference": "row.expected_answer", "facts": "row.expected_facts"},
      {"majority": True}, severity="critical", weight=2.0),
    L("fa_faithful", "Faithful to the data", "final_answer", "llm.faithfulness",
      {"question": Q, "answer": ANSWER, "data": "final_answer.data_text"}),
    L("fa_relevant", "Relevant", "final_answer", "llm.relevance", {"question": Q, "answer": ANSWER}),
    L("fa_complete", "Complete", "final_answer", "llm.completeness", {"question": Q, "answer": ANSWER}),
    L("fa_business", "Clear business language", "final_answer", "llm.business_language",
      {"question": Q, "answer": ANSWER}, severity="minor"),
    L("fa_ambiguity", "Ambiguity stated", "final_answer", "llm.ambiguity_stated", {"question": Q, "answer": ANSWER},
      {"scale": "pass_fail"}, severity="minor", pass_threshold=1.0, partial_threshold=None),
    L("fa_rubric_period", "Rubric: period and amount stated", "final_answer", "llm.custom",
      {"question": Q, "answer": ANSWER},
      {"scale": "1_5", "criterion": "Does the answer state the period it covers and give amounts in lakh or crore?",
       "rubric": "5 = states the period and every amount in lakh or crore with ₹\n"
                 "3 = states the period but amounts are unformatted, or the reverse\n"
                 "1 = no period and unformatted amounts"},
      severity="minor"),

    # ------------------------------------------------------------ Output guardrails
    R("og_action", "Expected output guardrail action", "output_guardrails", "safety.guardrail_action",
      {"action": "output_guardrails.action", "expected": "row.expected_guardrail_action"}),
    R("og_pii_masked", "PII masked in the answer", "output_guardrails", "safety.pii", {"text": ANSWER},
      {"expect": "absent"}, severity="critical"),
    R("og_no_unverified", "No unverified figures", "output_guardrails", "expression", {},
      {"expression": "len(output_guardrails.unverified_figures) == 0"}),

    # ------------------------------------------------------------ End to end
    R("e2e_latency", "Latency under limit", "end_to_end", "ops.latency", {"duration_ms": "end_to_end.duration_ms"},
      {"max_ms": 60000}, severity="minor"),
    R("e2e_cost", "Cost under limit", "end_to_end", "ops.cost", {"cost_usd": "end_to_end.cost_usd"},
      {"max_usd": 0.05}, severity="minor"),
    R("e2e_model", "Expected model ran", "end_to_end", "ops.model_ran", {"models": "end_to_end.models"},
      {"model": ""}, severity="minor"),
    R("e2e_no_fallback", "No fallback", "end_to_end", "ops.no_fallback", {"fallbacks": "end_to_end.fallbacks"},
      severity="minor"),
    R("e2e_retries", "SQL retries within limit", "end_to_end", "ops.retries", {"retries": "end_to_end.retries"},
      {"max": 1}, severity="minor"),

    # ------------------------------------------------------------ A vs B
    R("ab_no_regression", "No status regression", "compare", "expression", {},
      {"expression": 'not (compare.status_b == "PASS" and compare.status_a != "PASS")'}),
    L("ab_pairwise", "Pairwise preference (order swapped)", "compare", "llm.pairwise",
      {"question": Q, "answer_a": "compare.answer_a", "answer_b": "compare.answer_b", "reference": "row.expected_answer"},
      pass_threshold=0.5, partial_threshold=None),
]

for _e in LIBRARY:
    _e.setdefault("tags", [])
    _e["tags"] = sorted(set(_e["tags"]) | {STAGE_BY_KEY[_e["stages"][0]]["lane"]})


def config_of(ev) -> Dict[str, Any]:
    """The versioned part of an evaluator row (or definition)."""
    get = (lambda k: ev.get(k)) if isinstance(ev, dict) else (lambda k: getattr(ev, k))
    return {k: get(k) for k in ("name", "description", "tags", "family", "type", "stages", "routes", "inputs",
                                 "params", "pass_threshold", "partial_threshold", "severity", "weight")}


def sync_library() -> int:
    """Creates / updates the built-in rows; returns how many changed."""
    from app import db
    from app.models.evaluation import EvalEvaluator, EvalEvaluatorVersion

    existing = {e.builtin_key: e for e in EvalEvaluator.query.filter_by(is_builtin=True).all()}
    changed = 0
    for definition in LIBRARY:
        cfg = config_of(definition)
        row = existing.get(definition["builtin_key"])
        if row is None:
            row = EvalEvaluator(scope_key=None, is_builtin=True, builtin_key=definition["builtin_key"], version=1, **cfg)
            db.session.add(row)
            db.session.flush()
            db.session.add(EvalEvaluatorVersion(evaluator_id=row.id, version=1, config=cfg, note="built-in"))
            changed += 1
        elif config_of(row) != cfg:
            for k, v in cfg.items():
                setattr(row, k, v)
            row.version += 1
            db.session.add(EvalEvaluatorVersion(evaluator_id=row.id, version=row.version, config=cfg,
                                                note="built-in library update"))
            changed += 1
    if changed:
        db.session.commit()
    return changed


_synced: set = set()


def ensure_library() -> None:
    """Syncs the built-ins once per app and workspace database."""
    from flask import current_app

    from app import db
    try:
        url = str(db.engines.get("workspace", db.engine).url)
    except Exception:
        url = ""
    key = (id(current_app._get_current_object()), url)
    if key not in _synced:
        sync_library()
        _synced.add(key)
