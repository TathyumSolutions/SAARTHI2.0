"""Command-line entry point for the question-bank regression framework.

    python -m regression.run_regression --snapshot              # save expected results
    python -m regression.run_regression --stages                # checks needing no LLM
    python -m regression.run_regression --pipeline              # ask the real pipeline
    python -m regression.run_regression --pipeline --domain lending --ids S1,M2
    python -m regression.run_regression --check-params

Settings come from the environment (see regression/settings.py):
REGRESSION_DB_URL, REGRESSION_MODEL, REGRESSION_API_KEY, REGRESSION_OLLAMA_URL.
"""
import argparse
import dataclasses
import datetime
import os
import sys
from collections import Counter

from regression.bank import available_domains, load_bank
from regression.evaluator import final_status, grade
from regression.reference import load_snapshot, run_reference, run_sql, save_snapshot
from regression.report import write_report
from regression.settings import (
    demo_db_target, judge_api_key, judge_model, pipeline_api_key, pipeline_model,
)

# Placeholder -> (table, column) it must exist in.
_PARAM_LOOKUPS = {
    "loan_account_number": ("loans", "loan_account_number"),
    "agent_code": ("agents", "agent_code"),
    "branch_code": ("branches", "branch_code"),
    "supplier_code": ("suppliers", "supplier_code"),
    "f3_supplier_code": ("suppliers", "supplier_code"),
    "plant_code": ("plants", "plant_code"),
}


def _select(bank, ids):
    if not ids:
        return list(bank.questions)
    wanted = {i.strip() for i in ids.split(",") if i.strip()}
    return [q for q in bank.questions if q.id in wanted]


def cmd_snapshot(bank, questions) -> int:
    target = demo_db_target(bank.database)
    failures = 0
    for q in questions:
        if not q.has_reference:
            continue
        try:
            result = run_reference(q, target)
        except Exception as e:
            print(f"  {q.id:8} reference SQL failed: {e}")
            failures += 1
            continue
        meta = {"question": q.question, "database": bank.database, "params": bank.params,
                "data_scale": bank.data_scale,
                "saved": datetime.datetime.now().isoformat(timespec="seconds")}
        path = save_snapshot(bank.domain, q.id, result, meta)
        print(f"  {q.id:8} {result.row_count:5} rows -> {path.relative_to(path.parents[2])}")
    return failures


def cmd_check_params(bank) -> int:
    target = demo_db_target(bank.database)
    missing = 0
    for name, value in bank.params.items():
        if name not in _PARAM_LOOKUPS:
            continue
        table, column = _PARAM_LOOKUPS[name]
        found = run_sql(target, f"SELECT COUNT(*) FROM {table} WHERE {column} = '{value}'").rows[0][0]
        print(f"  {name:22} {value:14} {'ok' if found else 'NOT FOUND in ' + table}")
        missing += 0 if found else 1
    return missing


def cmd_stages(bank, questions) -> list:
    from regression.stage_checks import run_stage_checks
    results = run_stage_checks(bank, demo_db_target(bank.database), questions)
    for r in results:
        if r.status != "SKIP":
            print(f"  {r.question_id:10} {r.check:10} {r.status:5} {r.detail[:110]}")
    return [r.to_json() for r in results]


def _graded_outcome(outcome, execution):
    """The outcome to grade: the pipeline's answer text, with the rows from
    executing its SQL independently. Falls back to the rows the pipeline
    returned only when it produced no SQL to execute."""
    if execution is None or execution.result is None:
        return outcome
    return dataclasses.replace(outcome, columns=execution.result.columns, rows=execution.result.rows)


def cmd_pipeline(bank, questions, model, api_key, use_judge=True) -> list:
    from regression.executor import execute_generated_sql
    from regression.judge import judge_answer, make_judge
    from regression.pipeline_runner import PipelineSession

    target = demo_db_target(bank.database)
    judge_name = judge_model() if use_judge else None
    out = []
    with PipelineSession(target, model=model, api_key=api_key) as session:
        judge_call = make_judge(judge_name, judge_api_key()) if use_judge else None
        for q in questions:
            expected = load_snapshot(bank.domain, q.id)
            if expected is None and q.has_reference:
                expected = run_reference(q, target)
            outcome = session.ask(q.id, q.question)

            execution = None
            if outcome.sql:
                execution = execute_generated_sql(outcome.sql, target, pipeline_rows=outcome.rows)
            graded = _graded_outcome(outcome, execution)
            if execution is not None and execution.error and q.has_reference and not outcome.error:
                graded = dataclasses.replace(outcome, error=f"generated SQL failed when executed: {execution.error}")
            verdict = grade(q, expected, graded)

            judged = judge_answer(judge_call, q, expected, outcome, execution, model=judge_name) if judge_call else None
            status, reason = final_status(verdict.status, judged.verdict if judged else None, q.has_reference)
            judge_text = (judged.verdict or f"error: {judged.error}") if judged else "off"
            print(f"  {q.id:8} {status:7} exec={verdict.status:7} judge={judge_text[:30]:30} {outcome.duration_s:6.1f}s")
            out.append({"id": q.id, "category": q.category, "sources": q.sources, "question": q.question,
                        "status": status, "status_reason": reason,
                        "verdict": verdict.to_json(), "outcome": outcome.to_json(),
                        "execution": execution.to_json() if execution else None,
                        "judge": judged.to_json() if judged else None})
    return out


def cmd_app(bank, questions, model, api_key) -> list:
    """Every question through the whole chat router, with the domain's
    database, Excel cards and policy documents loaded (app_runner.py)."""
    from regression.app_runner import AppSession
    from regression.evaluator import grade_full

    target = demo_db_target(bank.database)
    out = []
    with AppSession(bank.domain, target, model=model, api_key=api_key) as session:
        for q in questions:
            expected = load_snapshot(bank.domain, q.id)
            if expected is None and q.has_reference:
                expected = run_reference(q, target)
            outcome = session.ask(q.id, q.question)
            verdict = grade_full(q, expected, outcome)
            print(f"  {q.id:8} {verdict.status:7} {outcome.duration_s:6.1f}s  [{outcome.route}] {verdict.detail[:100]}",
                  flush=True)
            out.append({"id": q.id, "category": q.category, "sources": q.sources, "question": q.question,
                        "status": verdict.status, "status_reason": "results and required facts (no judge)",
                        "verdict": verdict.to_json(), "outcome": outcome.to_json()})
    return out


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", default="all", help=f"one of {available_domains()} or 'all'")
    parser.add_argument("--ids", default="", help="comma-separated question ids")
    parser.add_argument("--snapshot", action="store_true", help="run reference SQL and save expected results")
    parser.add_argument("--check-params", action="store_true", help="check placeholder values exist in the data")
    parser.add_argument("--stages", action="store_true", help="run the stage checks that need no LLM")
    parser.add_argument("--pipeline", action="store_true", help="ask the real pipeline and grade its answers")
    parser.add_argument("--app", action="store_true",
                        help="ask the whole chat router with the database, Excel cards and documents loaded")
    parser.add_argument("--db-only", action="store_true", help="with --pipeline: only questions whose sources are just DB")
    parser.add_argument("--wording", default="original", choices=["original", "rewritten"],
                        help="ask the bank's original wording or regression/rewrites/<domain>.yaml")
    parser.add_argument("--model", default=None, help="overrides REGRESSION_MODEL")
    parser.add_argument("--judge-model", default=None, help="overrides REGRESSION_JUDGE_MODEL")
    parser.add_argument("--no-judge", action="store_true", help="grade on executed results only, without the LLM judge")
    args = parser.parse_args(argv)

    if not any((args.snapshot, args.check_params, args.stages, args.pipeline, args.app)):
        parser.error("choose at least one of --snapshot, --check-params, --stages, --pipeline, --app")

    domains = available_domains() if args.domain == "all" else [args.domain]
    model = args.model or pipeline_model()
    if args.judge_model:
        os.environ["REGRESSION_JUDGE_MODEL"] = args.judge_model
    run = {"started": datetime.datetime.now().isoformat(timespec="seconds"),
           "model": model if (args.pipeline or args.app) else None, "wording": args.wording,
           "judge_model": (judge_model() if not args.no_judge else None) if args.pipeline else None,
           "domains": {}}
    exit_code = 0
    for domain in domains:
        bank = load_bank(domain, args.wording)
        questions = _select(bank, args.ids)
        print(f"\n== {domain} ({bank.database}, {len(questions)} questions)")
        parts = {}
        if args.check_params:
            exit_code |= 1 if cmd_check_params(bank) else 0
        if args.snapshot:
            exit_code |= 1 if cmd_snapshot(bank, questions) else 0
        if args.stages:
            parts["stage"] = cmd_stages(bank, questions)
            exit_code |= 1 if any(s["status"] == "FAIL" for s in parts["stage"]) else 0
        if args.pipeline:
            asked = [q for q in questions if q.is_db_only] if args.db_only else questions
            parts["pipeline"] = cmd_pipeline(bank, asked, model, pipeline_api_key(), use_judge=not args.no_judge)
            counts = Counter(r["status"] for r in parts["pipeline"])
            print("  summary:", dict(counts))
            exit_code |= 1 if counts.get("FAIL") or counts.get("ERROR") or counts.get("REVIEW") else 0
        if args.app:
            asked = [q for q in questions if q.is_db_only] if args.db_only else questions
            parts["pipeline"] = cmd_app(bank, asked, model, pipeline_api_key())
            counts = Counter(r["status"] for r in parts["pipeline"])
            print("  summary:", dict(counts))
            exit_code |= 1 if counts.get("FAIL") or counts.get("ERROR") else 0
        if parts:
            run["domains"][domain] = parts
    if run["domains"]:
        md, js = write_report(run)
        print(f"\nReport: {md}\n        {js}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
