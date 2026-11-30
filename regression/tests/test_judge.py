"""LLM judge: prompt content, reply parsing, and how its verdict combines
with the executed-results grade. No LLM is called - `call` is a stand-in."""
from regression.bank import Question
from regression.evaluator import ERROR, FAIL, PARTIAL, PASS, REVIEW, final_status
from regression.executor import Execution
from regression.judge import SYSTEM_PROMPT, build_prompt, judge_answer, parse_verdict
from regression.pipeline_runner import PipelineOutcome
from regression.reference import ResultSet


def _question():
    return Question(id="TXT-M4", domain="lending", category="medium", sources=["DB"],
                    question="Which agents sourced the most disbursed loans last financial year?",
                    expected_logic="Last FY = April-March. loans -> loan_applications -> agents.",
                    reference_sql="SELECT 1", compare={"mode": "set"},
                    notes={"ambiguity": '"Last financial year" must be April-March.'})


def test_prompt_carries_everything_the_judge_needs():
    reference = ResultSet(columns=["agent", "loans"], rows=[["A", 23], ["B", 21]])
    outcome = PipelineOutcome(question_id="TXT-M4", sql="SELECT agent, count(*) FROM x",
                              message="Varsha Chadha sourced the most.")
    execution = Execution(sql="SELECT ...", result=ResultSet(columns=["agent", "n"], rows=[["A", 19]]),
                          notes=["pipeline returned 2 rows; its SQL returns 1"])
    prompt = build_prompt(_question(), reference, outcome, execution)
    for needle in ("Which agents sourced", "April-March", "REFERENCE SQL", "REFERENCE RESULT",
                   '["A", 23]', "ASSISTANT SQL", "SELECT agent, count(*) FROM x",
                   "executed independently", '["A", 19]', "pipeline returned 2 rows", "Varsha Chadha"):
        assert needle in prompt, needle


def test_prompt_reports_sql_that_failed_to_execute():
    outcome = PipelineOutcome(question_id="X", sql="SELECT nope")
    prompt = build_prompt(_question(), None, outcome, Execution(error="UndefinedTable: nope"))
    assert "failed to execute: UndefinedTable" in prompt


def test_parse_plain_fenced_and_wrapped_replies():
    body = '{"verdict": "Partially Correct", "answers_the_question": true, "logic_issues": ["calendar year used"], "reasoning": "r"}'
    for text in (body, f"```json\n{body}\n```", f"Here is my review:\n{body}\nThanks"):
        v = parse_verdict(text)
        assert v.verdict == "partially_correct" and v.logic_issues == ["calendar year used"] and not v.error


def test_parse_rejects_bad_replies():
    assert parse_verdict("looks fine to me").error
    assert parse_verdict('{"verdict": "great"}').error
    assert parse_verdict('{"verdict": ').error


def test_judge_call_failure_is_recorded_not_raised():
    def broken(system, user):
        raise RuntimeError("401 unauthorized")
    v = judge_answer(broken, _question(), None, PipelineOutcome(question_id="X"), None, model="m")
    assert v.verdict is None and "401" in v.error


def test_judge_receives_system_prompt():
    seen = {}

    def call(system, user):
        seen["system"] = system
        return '{"verdict": "correct", "logic_issues": [], "reasoning": "ok"}'
    v = judge_answer(call, _question(), None, PipelineOutcome(question_id="X"), None)
    assert v.verdict == "correct" and seen["system"] == SYSTEM_PROMPT


def test_final_status_table():
    assert final_status(PASS, "correct", True)[0] == PASS
    assert final_status(PASS, "incorrect", True)[0] == REVIEW
    assert final_status(PASS, "partially_correct", True)[0] == REVIEW
    assert final_status(FAIL, "correct", True)[0] == REVIEW
    assert final_status(PARTIAL, "partially_correct", True)[0] == PARTIAL
    assert final_status(FAIL, "incorrect", True)[0] == FAIL
    assert final_status(PARTIAL, "incorrect", True)[0] == FAIL
    assert final_status(ERROR, "correct", True)[0] == ERROR
    assert final_status(PARTIAL, None, True)[0] == PARTIAL           # no judge
    assert final_status(PARTIAL, "correct", False)[0] == PASS        # no reference: judge decides
    assert final_status(FAIL, None, False)[0] == FAIL                # no reference, no judge: key facts
