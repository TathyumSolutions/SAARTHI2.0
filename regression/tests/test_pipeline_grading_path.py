"""End-to-end grading path against the real demo databases, with a
stand-in pipeline that answers with the reference SQL and a stand-in judge.
Every question with reference SQL must then come out PASS - this checks the
plumbing (independent execution, grading, judge, combined status), not any
model. Skipped when the demo databases are not reachable."""
import dataclasses

import psycopg2
import pytest

from regression import run_regression
from regression.bank import available_domains, load_bank
from regression.executor import execute_generated_sql
from regression.pipeline_runner import PipelineOutcome
from regression.settings import demo_db_target


def _reachable(dbname):
    try:
        psycopg2.connect(**demo_db_target(dbname).as_psycopg2(), connect_timeout=3).close()
        return True
    except Exception:
        return False


class _ReferenceAnsweringSession:
    """Stands in for PipelineSession: 'answers' each question with its own
    reference SQL, returning the executed rows like the pipeline would."""
    def __init__(self, target, model, api_key=""):
        self.target, self.bank = target, None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ask(self, question_id, question):
        q = self.bank.get(question_id)
        if not q.reference_sql:
            return PipelineOutcome(question_id=question_id, message="The data does not hold this; "
                                   + " ".join(q.expected_facts))
        ex = execute_generated_sql(q.reference_sql, self.target)
        return PipelineOutcome(question_id=question_id, sql=q.reference_sql,
                               columns=ex.result.columns, rows=ex.result.rows, message="answer")


@pytest.mark.parametrize("domain", available_domains())
def test_reference_answers_pass_through_the_whole_grading_path(domain, monkeypatch):
    bank = load_bank(domain)
    if not _reachable(bank.database):
        pytest.skip(f"{bank.database} not reachable")

    import regression.pipeline_runner as pr
    import regression.judge as judge
    session = _ReferenceAnsweringSession(None, None)

    def make_session(target, model, api_key=""):
        session.target, session.bank = target, bank
        return session
    monkeypatch.setattr(pr, "PipelineSession", make_session)
    monkeypatch.setattr(judge, "make_judge", lambda model, key="": (
        lambda system, user: '{"verdict": "correct", "logic_issues": [], "reasoning": "matches"}'))

    questions = [q for q in bank.questions if q.has_reference or q.category == "refusal"]
    results = run_regression.cmd_pipeline(bank, questions, model="stand-in", api_key="", use_judge=True)
    not_passing = {r["id"]: (r["status"], r["verdict"]["detail"]) for r in results if r["status"] != "PASS"}
    assert not not_passing
    assert all(r["execution"] is None or r["execution"]["error"] is None for r in results)
