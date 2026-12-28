"""
scripts/coverage_workbook/run_cycle.py: only rows marked Y in "Run in this
cycle" run, and each becomes P (passed), F (failed) or C (cannot test).
pytest and the question-bank run are replaced by recorded results here.
"""
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "coverage_workbook"))

import cycle  # noqa: E402
import run_cycle  # noqa: E402

HEAD = ["Test case", "Feature", "Feature name / source", "Scenario / question", "Steps", "Expected result",
        "Type", "Priority", "Automated?", "Existing test / where", "Status", cycle.COLUMN, *cycle.RESULT_COLUMNS]
QUESTIONS = [{"id": "LEN-S1", "category": "1 Simple (DB)"}, {"id": "LEN-T1", "category": "4 Two source types"},
             {"id": "MFG-S1", "category": "1 Simple (DB)"}]


def workbook(tmp_path, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Test Cases"
    ws.append(HEAD)
    for case, where, flag in rows:
        ws.append([case, case[3:6], "", f"scenario {case}", "", "", "Unit", "P1", "Yes", where, "Passing", flag, None, None, None])
    wb.create_sheet("Summary")
    path = tmp_path / "book.xlsx"
    wb.save(path)
    return path


@pytest.fixture
def fake_runs(monkeypatch, tmp_path):
    junit = {
        "tests/test_a.py::test_ok": ("passed", ""),
        "tests/test_a.py::test_bad": ("failed", "assert 1 == 2"),
        "tests/test_b.py::test_ok": ("passed", ""),
        "tests/llm/test_x.py::test_ai": ("skipped", "CANNOT TEST: no AI model configured"),
    }
    calls = {}

    def run_pytest(refs, out_dir):
        calls["pytest"] = refs
        missing = {r: f"no test {r} collected" for r in refs if "missing" in r}
        return junit, missing

    def run_eval(ids, out_dir):
        calls["eval"] = ids
        return {"LEN-S1": {"id": "LEN-S1", "verdict": "PASS"},
                "MFG-S1": {"id": "MFG-S1", "verdict": "FAIL", "score": "0.2", "notes": "numbers missed"}}, ""

    monkeypatch.setattr(run_cycle, "run_pytest", run_pytest)
    monkeypatch.setattr(run_cycle, "run_eval", run_eval)
    monkeypatch.setattr(run_cycle, "questions", lambda: QUESTIONS)
    monkeypatch.setattr(run_cycle, "REPORTS", tmp_path / "reports")
    return calls


def marks(path):
    ws = load_workbook(path)["Test Cases"]
    hdr = {c.value: c.column for c in ws[1]}
    return {ws.cell(r, 1).value: (ws.cell(r, hdr[cycle.COLUMN]).value, ws.cell(r, hdr["Result"]).value,
                                  ws.cell(r, hdr["Details"]).value) for r in range(2, ws.max_row + 1)}


def test_only_y_rows_run_and_become_p_f_or_c(tmp_path, fake_runs):
    book = workbook(tmp_path, [
        ("TC-F01-01", "tests/test_b.py::test_ok", "Y"),
        ("TC-F01-02", "tests/test_a.py", "Y"),                    # one of its tests fails
        ("TC-F01-03", "-", "Y"),                                  # no automated test
        ("TC-F01-04", "tests/llm/test_x.py::test_ai", "Y"),       # AI test, no model
        ("TC-F01-05", "tests/test_a.py::test_bad", "N"),          # not in this cycle
        ("TC-F01-06", "tests/test_b.py::test_ok", "F"),           # earlier result kept
        ("TC-LEN-S1", "tests/eval/catalogue/lending.yaml", "Y"),
        ("TC-MFG-S1", "tests/eval/catalogue/manufacturing.yaml", "Y"),
        ("TC-F02-01", "tests/test_missing.py::test_gone", "Y"),
    ])
    assert run_cycle.main(["--workbook", str(book)]) == 1  # a failure -> exit code 1
    got = marks(book)
    assert got["TC-F01-01"][:2] == ("P", "PASS")
    assert got["TC-F01-02"][:2] == ("F", "FAIL") and "test_bad" in got["TC-F01-02"][2]
    assert got["TC-F01-03"][:2] == ("C", "CANNOT TEST") and "by hand" in got["TC-F01-03"][2]
    assert got["TC-F01-04"][0] == "C" and "no AI model" in got["TC-F01-04"][2]
    assert got["TC-F01-05"] == ("N", None, None)
    assert got["TC-F01-06"] == ("F", None, None)
    assert got["TC-LEN-S1"][0] == "P"
    assert got["TC-MFG-S1"][0] == "F" and "numbers missed" in got["TC-MFG-S1"][2]
    assert got["TC-F02-01"][0] == "C" and "collected" in got["TC-F02-01"][2]
    assert "tests/test_a.py::test_bad" not in fake_runs["pytest"]  # the N row did not run
    assert fake_runs["eval"] == ["LEN-S1", "MFG-S1"]


def test_select_marks_rows_y_and_also_reruns_failed(tmp_path, fake_runs):
    book = workbook(tmp_path, [
        ("TC-F07-01", "tests/test_b.py::test_ok", "N"),
        ("TC-F08-01", "tests/test_b.py::test_ok", "F"),
        ("TC-F09-01", "tests/test_b.py::test_ok", "N"),
    ])
    assert run_cycle.main(["--workbook", str(book), "--select", "F07", "--also", "F"]) == 0
    got = marks(book)
    assert got["TC-F07-01"][0] == "P" and got["TC-F08-01"][0] == "P"
    assert got["TC-F09-01"][0] == "N"


def test_nothing_selected_changes_nothing(tmp_path, fake_runs):
    book = workbook(tmp_path, [("TC-F01-01", "tests/test_b.py::test_ok", "N")])
    assert run_cycle.main(["--workbook", str(book)]) == 0
    assert marks(book)["TC-F01-01"] == ("N", None, None)
    assert "pytest" not in fake_runs


def test_a_case_with_an_ai_part_that_cannot_run_is_c_not_p(tmp_path, monkeypatch, fake_runs):
    monkeypatch.setattr(run_cycle, "run_eval", lambda ids, out: ({}, "CANNOT TEST: Saarthi is not running"))
    book = workbook(tmp_path, [("TC-F15-01", "tests/test_b.py::test_ok; eval:category=1", "Y")])
    run_cycle.main(["--workbook", str(book)])
    mark, _, details = marks(book)["TC-F15-01"]
    assert mark == "C" and "not running" in details


@pytest.mark.parametrize("where, expected", [
    ("eval:all", ["LEN-S1", "LEN-T1", "MFG-S1"]),
    ("eval:category=1", ["LEN-S1", "MFG-S1"]),
    ("eval:category=1,4", ["LEN-S1", "LEN-T1", "MFG-S1"]),
    ("eval:LEN-T1,MFG-S1", ["LEN-T1", "MFG-S1"]),
])
def test_eval_selectors(where, expected):
    assert sorted(run_cycle.plan_for("TC-F55-01", where, QUESTIONS)["eval"]) == expected


def test_question_case_and_pytest_refs_are_planned():
    plan = run_cycle.plan_for("TC-F03-01", "tests/e2e/test_x.py::test_y, tests/test_z.py", QUESTIONS)
    assert plan == {"pytest": ["tests/e2e/test_x.py::test_y", "tests/test_z.py"], "eval": []}
    question = run_cycle.plan_for("TC-LEN-S1", "tests/eval/catalogue/lending.yaml", QUESTIONS)
    assert question == {"pytest": [], "eval": ["LEN-S1"]}


def test_build_keeps_the_cycle_column_across_a_rebuild():
    """build.py reads the old sheet and carries Run in this cycle + results
    over by feature and scenario."""
    src = (ROOT / "scripts" / "coverage_workbook" / "build.py").read_text(encoding="utf-8")
    assert "_previous_cycle_values" in src and "cycle.case_key" in src
    assert cycle.case_key("F01", " Super  admin\ncreates ") == "F01|Super admin creates"
