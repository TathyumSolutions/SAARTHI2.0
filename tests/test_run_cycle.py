"""
scripts/coverage_workbook: run_cycle.py runs only the rows marked Y in "Run
in this cycle" and writes P / F / C into Status (Run in this cycle stays Y
or N); record_results.py writes Status for every row from a pytest run.
pytest and the question-bank run are replaced by recorded results here.
"""
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "coverage_workbook"))

import cycle  # noqa: E402
import record_results  # noqa: E402
import results  # noqa: E402
import run_cycle  # noqa: E402

HEAD = ["Test case", "Feature", "Feature name", "Scenario", "Steps", "Expected result", "Type", "Priority",
        "Automated?", "Test", "Code tested", cycle.COLUMN, "Status", "Run date", "Details"]
QUESTIONS = [{"id": "LEN-S1", "category": "1 Simple (DB)"}, {"id": "LEN-T1", "category": "4 Two source types"},
             {"id": "MFG-S1", "category": "1 Simple (DB)"}]
JUNIT = {
    "tests/test_a.py::test_ok": ("passed", ""),
    "tests/test_a.py::test_bad": ("failed", "assert 1 == 2"),
    "tests/test_b.py::test_ok": ("passed", ""),
    "tests/test_b.py::test_param[1]": ("passed", ""),
    "tests/test_b.py::test_param[2]": ("passed", ""),
    "tests/test_b.py::test_needs_pg": ("skipped", "CANNOT TEST: no PostgreSQL reachable"),
    "tests/llm/test_x.py::test_ai": ("skipped", "CANNOT TEST: no AI model configured"),
}


def workbook(tmp_path, rows):
    wb = Workbook()
    ws = wb.active
    ws.title = "Test Cases"
    ws.append(HEAD)
    for case, test, flag in rows:
        ws.append([case, case[3:6], "", f"scenario {case}", "", "", "Unit", "P1", "Yes", test, "", flag,
                   None, None, None])
    path = tmp_path / "book.xlsx"
    wb.save(path)
    return path


@pytest.fixture(autouse=True)
def fake_runs(monkeypatch, tmp_path):
    calls = {}

    def run_pytest(refs, out_dir):
        calls["pytest"] = refs
        return JUNIT

    def run_eval(ids, out_dir):
        calls["eval"] = ids
        return {"LEN-S1": {"id": "LEN-S1", "verdict": "PASS"},
                "MFG-S1": {"id": "MFG-S1", "verdict": "FAIL", "score": "0.2", "notes": "numbers missed"}}, ""

    monkeypatch.setattr(run_cycle, "run_pytest", run_pytest)
    monkeypatch.setattr(run_cycle, "run_eval", run_eval)
    monkeypatch.setattr(results, "_QUESTIONS", QUESTIONS)
    monkeypatch.setattr(run_cycle, "REPORTS", tmp_path / "reports")
    return calls


def marks(path):
    ws = load_workbook(path)["Test Cases"]
    hdr = {c.value: c.column for c in ws[1]}
    return {ws.cell(r, 1).value: (ws.cell(r, hdr[cycle.COLUMN]).value, ws.cell(r, hdr["Status"]).value,
                                  ws.cell(r, hdr["Details"]).value) for r in range(2, ws.max_row + 1)}


def test_only_y_rows_run_and_their_status_becomes_p_f_or_c(tmp_path, fake_runs):
    book = workbook(tmp_path, [
        ("TC-F01-01", "tests/test_b.py::test_ok", "Y"),
        ("TC-F01-02", "tests/test_a.py::test_bad", "Y"),
        ("TC-F01-03", "manual:needs a real SharePoint site", "Y"),
        ("TC-F01-04", "tests/llm/test_x.py::test_ai", "Y"),
        ("TC-F01-05", "tests/test_a.py::test_ok", "N"),          # not in this cycle
        ("TC-F01-06", "tests/test_b.py::test_param", "Y"),       # all variants pass
        ("TC-F01-07", "tests/test_b.py::test_needs_pg", "Y"),
        ("TC-LEN-S1", "eval:LEN-S1", "Y"),
        ("TC-MFG-S1", "eval:MFG-S1", "Y"),
        ("TC-F02-01", "tests/test_missing.py::test_gone", "Y"),
    ])
    assert run_cycle.main(["--workbook", str(book)]) == 1  # a failure -> exit code 1
    got = marks(book)
    assert got["TC-F01-01"][:2] == ("Y", "P")
    assert got["TC-F01-02"][:2] == ("Y", "F") and "assert 1 == 2" in got["TC-F01-02"][2]
    assert got["TC-F01-03"][:2] == ("Y", "C") and "SharePoint" in got["TC-F01-03"][2]
    assert got["TC-F01-04"][1] == "C" and "OPENAI_API_KEY" in got["TC-F01-04"][2]
    assert got["TC-F01-05"] == ("N", None, None)
    assert got["TC-F01-06"][1] == "P"
    assert got["TC-F01-07"][1] == "C" and "PostgreSQL" in got["TC-F01-07"][2]
    assert got["TC-LEN-S1"][1] == "P"
    assert got["TC-MFG-S1"][1] == "F" and "numbers missed" in got["TC-MFG-S1"][2]
    assert got["TC-F02-01"][1] == "C" and "did not run" in got["TC-F02-01"][2]
    assert "tests/test_a.py::test_ok" not in fake_runs["pytest"]  # the N row did not run
    assert fake_runs["eval"] == ["LEN-S1", "MFG-S1"]


def test_select_marks_rows_y(tmp_path):
    book = workbook(tmp_path, [("TC-F07-01", "tests/test_b.py::test_ok", "N"),
                               ("TC-F09-01", "tests/test_b.py::test_ok", "N")])
    assert run_cycle.main(["--workbook", str(book), "--select", "F07"]) == 0
    got = marks(book)
    assert got["TC-F07-01"][:2] == ("Y", "P")
    assert got["TC-F09-01"] == ("N", None, None)


def test_nothing_selected_changes_nothing(tmp_path, fake_runs):
    book = workbook(tmp_path, [("TC-F01-01", "tests/test_b.py::test_ok", "N")])
    assert run_cycle.main(["--workbook", str(book)]) == 0
    assert marks(book)["TC-F01-01"] == ("N", None, None)
    assert "pytest" not in fake_runs


def test_question_bank_that_cannot_run_is_c(tmp_path, monkeypatch):
    monkeypatch.setattr(run_cycle, "run_eval", lambda ids, out: ({}, "CANNOT TEST: Saarthi is not running"))
    book = workbook(tmp_path, [("TC-F15-01", "eval:category=1", "Y")])
    run_cycle.main(["--workbook", str(book)])
    _, mark, details = marks(book)["TC-F15-01"]
    assert mark == "C" and "not running" in details


@pytest.mark.parametrize("test, expected", [
    ("eval:all", ["LEN-S1", "LEN-T1", "MFG-S1"]),
    ("eval:category=1", ["LEN-S1", "MFG-S1"]),
    ("eval:category=1,4", ["LEN-S1", "LEN-T1", "MFG-S1"]),
    ("eval:LEN-T1,MFG-S1", ["LEN-T1", "MFG-S1"]),
])
def test_eval_selectors(test, expected):
    assert sorted(results.eval_ids(test)) == expected


def test_record_results_writes_every_row_and_keeps_the_y_n_column(tmp_path):
    book = workbook(tmp_path, [("TC-F01-01", "tests/test_b.py::test_ok", "N"),
                               ("TC-F01-02", "tests/test_a.py::test_bad", "Y")])
    junit = tmp_path / "junit.xml"
    junit.write_text("""<testsuites><testsuite>
      <testcase classname="tests.test_b" name="test_ok"/>
      <testcase classname="tests.test_a" name="test_bad"><failure message="assert 1 == 2"/></testcase>
    </testsuite></testsuites>""")
    assert record_results.main(["--junit", str(junit), "--workbook", str(book)]) == 0
    got = marks(book)
    assert got["TC-F01-01"][:2] == ("N", "P")
    assert got["TC-F01-02"][:2] == ("Y", "F")


def test_browser_rows_link_their_screenshot(tmp_path, monkeypatch):
    monkeypatch.setattr(results, "SHOTS", tmp_path)
    (tmp_path / "test_view.png").write_bytes(b"png")
    assert results.screenshot_for("tests/e2e/test_x.py::test_view") == tmp_path / "test_view.png"
    assert results.screenshot_for("tests/test_x.py::test_view") is None


def test_build_keeps_run_in_this_cycle_and_results_across_a_rebuild():
    src = (ROOT / "scripts" / "coverage_workbook" / "build.py").read_text(encoding="utf-8")
    assert "previous_values" in src and "cycle.case_key" in src
    assert cycle.case_key("F01", "tests/x.py::t", " Super  admin\ncreates ") == "F01|tests/x.py::t|Super admin creates"
