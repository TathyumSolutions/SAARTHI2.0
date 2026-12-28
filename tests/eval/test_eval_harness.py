"""Checks for the question-bank evaluation harness itself.

These need no database and no AI model: they check the catalogue is
complete, the committed expected answers match it, and the scorer passes a
correct answer and fails a wrong one.
"""
import json

import pytest

from tests.eval import run_eval
from tests.eval.catalogue_io import all_questions, load_expected, render_question
from tests.eval.scoring import AnswerView, numbers_in_text, score_question

QUESTIONS = list(all_questions())
SOURCE_TYPES = {"Database", "Spreadsheet", "Files", "API"}
# References whose correct answer has no rows ("none found").
EMPTY_OK = {("MFG-T2", "missing_reason"), ("LQ-C2", "declining_regions")}


def _expected(name, qid):
    return load_expected(name).get("questions", {}).get(qid, {})


def perfect_response(name, q):
    """A response that shows every reference row and says every fact."""
    table = []
    for ref in q.get("reference") or []:
        if ref.get("role") in ("info", "alternative"):
            continue
        res = _expected(name, q["id"])[ref["name"]]
        table += [dict(zip(res["columns"], row)) for row in res["rows"]]
    sources = [f"demo<{s}>" for s in q.get("expect_sources") or []]
    return {"answer": "Here is the result.", "table": table, "sources": sources}


def test_catalogue_has_every_question():
    by_cat = {}
    for name, _, q in QUESTIONS:
        by_cat[name] = by_cat.get(name, 0) + 1
    # 15 bank questions + 3 API + refusals per bank, and the 15 in LoanQestions.txt
    assert by_cat == {"lending": 25, "manufacturing": 23, "loan_questions": 15}
    ids = [q["id"] for _, _, q in QUESTIONS]
    assert len(ids) == len(set(ids)), "question ids must be unique"


@pytest.mark.parametrize("name,cat,q", QUESTIONS, ids=[q["id"] for _, _, q in QUESTIONS])
def test_question_is_complete(name, cat, q):
    text = render_question(cat, q)
    assert ":" + "as_of" not in text and "{" not in text
    assert set(q.get("expect_sources") or []) <= SOURCE_TYPES
    checks = (any(r.get("keys") or r.get("text_keys") for r in q.get("reference") or [])
              or q.get("facts") or q.get("expect_refusal") or q.get("scorable") is False)
    assert checks, "a question needs something to score"
    exp = _expected(name, q["id"])
    for ref in q.get("reference") or []:
        assert ref["name"] in exp, f"run: python -m tests.eval.build_expected --only {q['id']}"
        res = exp[ref["name"]]
        if (q["id"], ref["name"]) not in EMPTY_OK:
            assert res["row_count"] > 0, "reference query returned no rows"
        for k in (ref.get("keys") or []) + (ref.get("text_keys") or []):
            assert k in res["columns"], f"{ref['name']} has no column {k}"


def test_expected_answers_come_from_the_seeded_data():
    for name in ("lending", "loan_questions"):
        fp = load_expected(name)["fingerprint"]
        assert fp["loans"] == 108220 and fp["repayment_schedule"] == 6252275
    fp = load_expected("manufacturing")["fingerprint"]
    assert fp["purchase_orders"] == 3042 and fp["production_log"] == 7708950


@pytest.mark.parametrize(
    "name,cat,q",
    [t for t in QUESTIONS if t[2].get("reference") and not t[2].get("facts") and t[2].get("scorable") is not False],
    ids=lambda v: v["id"] if isinstance(v, dict) and "id" in v else "",
)
def test_correct_answer_passes(name, cat, q):
    view = AnswerView.from_response(perfect_response(name, q))
    s = score_question(q, _expected(name, q["id"]), view)
    assert s.verdict == "PASS", s


def test_wrong_numbers_fail():
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "LEN-S1")
    resp = perfect_response(name, q)
    for row in resp["table"]:
        row["loans"] += 7
        row["disbursed"] *= 1.1
    s = score_question(q, _expected(name, q["id"]), AnswerView.from_response(resp))
    assert s.numbers == 0 and s.verdict != "PASS"


def test_wrong_source_is_reported():
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "MFG-T1")
    resp = perfect_response(name, q)
    resp["sources"] = ["demo<Database>"]
    s = score_question(q, _expected(name, q["id"]), AnswerView.from_response(resp))
    assert s.route_ok is False and s.verdict != "PASS"
    assert "missing source: Spreadsheet" in s.notes


def test_numbers_written_in_words_count():
    # LEN-S1: Active 52,488 loans, Rs 35,590,357,000 disbursed
    found = {round(c.value) for c in numbers_in_text("52,488 active loans worth ₹3,559.04 crore")}
    assert 52488 in found and 35590400000 in found
    view = AnswerView.from_response({"answer": "Active: 52,488 loans, ₹3,559.04 Cr; Closed ₹2,340.82 crore"})
    assert view.has_number(35590357000.0) and view.has_number(23408193000.0)
    assert not view.has_number(35990357000.0)
    assert view.has_number(52488) and not view.has_number(52489)


def test_percent_and_fraction_both_match():
    assert AnswerView.from_response({"answer": "approval rate 76.9%"}).has_number(76.92)
    assert AnswerView.from_response({"table": [{"rate": 0.7692}], "answer": "x"}).has_number(76.92)
    assert not AnswerView.from_response({"answer": "approval rate 79%"}).has_number(76.92)


def test_refusal_scoring():
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "LEN-R1")
    good = {"answer": "The data does not record restructuring: there is no restructured flag column, so I can't list them."}
    bad = {"answer": "12 loans were restructured, with ₹4.2 crore outstanding.", "table": [{"loans": 12}]}
    assert score_question(q, {}, AnswerView.from_response(good)).verdict == "PASS"
    assert score_question(q, {}, AnswerView.from_response(bad)).verdict != "PASS"


def test_fact_questions():
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "LEN-T3")
    good = {"answer": "The highest Gold Loan and LAP slab is 1.29%, so no slab exceeds the 1.5% cap. "
                      "The product policy that sets the cap was not provided, so the documents cannot confirm it.",
            "sources": ["card<Spreadsheet>", "policy<Files>"]}
    s = score_question(q, {}, AnswerView.from_response(good))
    assert s.verdict == "PASS", s
    s = score_question(q, {}, AnswerView.from_response({**good, "answer": "Yes, the cap is confirmed."}))
    assert s.verdict == "FAIL" and len(s.facts_missed) == 3


def test_error_and_skip():
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "LEN-S1")
    assert score_question(q, {}, AnswerView.from_response(None, "HTTP 500")).verdict == "ERROR"
    name, cat, q = next(t for t in QUESTIONS if t[2]["id"] == "LEN-F2")
    assert score_question(q, {}, AnswerView.from_response({"answer": "Pune"})).verdict == "SKIPPED"


def test_runner_end_to_end(tmp_path, monkeypatch):
    """The runner logs in, asks each question, and writes the report."""
    by_id = {q["id"]: (n, q) for n, _, q in QUESTIONS}
    asked = []

    class FakeSaarthi:
        def __init__(self, base_url, timeout):
            pass

        def login(self, email, password):
            assert (email, password) == ("eval@acme.test", "secret")

        def ask(self, question, model, session_id):
            asked.append(question)
            qid = "LEN-S1" if "each status, and what is their total" in question else "LEN-S2"
            n, q = by_id[qid]
            return perfect_response(n, q), None, 0.01

    monkeypatch.setattr(run_eval, "Saarthi", FakeSaarthi)
    monkeypatch.setattr(run_eval.time, "sleep", lambda s: None)
    code = run_eval.main(["--email", "eval@acme.test", "--password", "secret", "--model", "test-model",
                          "--only", "LEN-S1,LEN-S2,LEN-F2", "--out", str(tmp_path)])
    assert code == 0
    assert len(asked) == 2, "the unscorable question is not sent"
    assert asked[0].startswith("Answer as of 2026-08-22")
    assert "2026-08-22" in asked[1] and ":as_of" not in asked[1]
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["verdicts"] == {"PASS": 2, "PARTIAL": 0, "FAIL": 0, "ERROR": 0, "SKIPPED": 1}
    assert "| LEN-S1 | PASS |" in (tmp_path / "report.md").read_text(encoding="utf-8")

    # Scoring the saved answers again gives the same result.
    assert run_eval.main(["--rescore", str(tmp_path / "responses.jsonl")]) == 0
    assert json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))["verdicts"]["PASS"] == 2
