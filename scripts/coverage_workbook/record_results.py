"""Write test results into the Test Cases sheet as PASS / FAIL.

    # 1. run the tests and keep their results
    python -m pytest tests --junitxml=test-results.xml
    # 2. (optional) ask Saarthi the bank questions with a real model
    python -m tests.eval.run_eval --base-url ... --email ... --model ...
    # 3. record both in docs/Saarthi_Feature_Test_Coverage.xlsx
    python scripts/coverage_workbook/record_results.py --junit test-results.xml --eval latest

Fills three columns on the Test Cases sheet, and a "LAST TEST RUN" block on
the Summary sheet:

  Result   PASS / FAIL / PARTIAL / ERROR / SKIPPED, from the tests;
           "Not run - check by hand" where no automated test exists yet
           (type Pass or Fail there yourself), or "Not run - needs AI run"
           for AI evaluation cases without an evaluation run
  Run date when the result was recorded
  Details  failing test names and their first error line, or what the
           evaluation found missing

Results come from:
  - a test case's "Existing test / where" column: a test file (all its
    tests), a folder, or file::test (that test, all parameter variants);
  - for question cases (TC-LEN-.., TC-MFG-.., TC-LQ-..), results.csv of the
    evaluation run (--eval latest takes the newest tests/eval/reports run).

Only these three columns and the Summary block change. A rebuild with
build.py keeps them (and "Run in this cycle"). To run only the cases you
pick and mark them P / F / C, use run_cycle.py instead.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = Path(__file__).resolve().parents[2]
WORKBOOK = ROOT / "docs" / "Saarthi_Feature_Test_Coverage.xlsx"
REPORTS = ROOT / "tests" / "eval" / "reports"

GREEN = PatternFill("solid", fgColor="C6EFCE")
AMBER = PatternFill("solid", fgColor="FFEB9C")
RED = PatternFill("solid", fgColor="FFC7CE")
GREY = PatternFill("solid", fgColor="EDEDED")
HEAD = PatternFill("solid", fgColor="1F3864")
FONT = Font(name="Arial", size=10)
BOLD = Font(name="Arial", size=10, bold=True)
WHITE = Font(name="Arial", size=10, bold=True, color="FFFFFF")

NOT_AUTOMATED = "Not run - check by hand"
NEEDS_AI = "Not run - needs AI run"
TEST_REF = re.compile(r"tests/[\w/]*?(?:\.py(?:::\w+(?:\[[^\]\s]*\])?)?|(?=[\s,]|$))")


# ---------------------------------------------------------------- pytest results
def read_junit(path: Path) -> dict[str, tuple[str, str]]:
    """{'tests/e2e/test_x.py::test_name[param]': (outcome, message)}.
    outcome: passed, failed, xfail, skipped."""
    out = {}
    for tc in ET.parse(path).getroot().iter("testcase"):
        cls, name = tc.get("classname", ""), tc.get("name", "")
        file = tc.get("file") or cls.replace(".", "/") + ".py"
        outcome, msg = "passed", ""
        for child in tc:
            if child.tag in ("failure", "error"):
                outcome, msg = "failed", (child.get("message") or child.text or "").strip()
            elif child.tag == "skipped":
                kind = (child.get("type") or "") + " " + (child.get("message") or "")
                outcome = "xfail" if "xfail" in kind.lower() else "skipped"
                msg = (child.get("message") or "").strip()
        out[f"{file}::{name}"] = (outcome, msg.splitlines()[0][:200] if msg else "")
    return out


def result_for_refs(refs: list[str], junit: dict) -> tuple[str, str] | None:
    """Combine the results of every test the references point at."""
    hits = {}
    for ref in refs:
        for tid, res in junit.items():
            path, _, name = tid.partition("::")
            if "::" in ref:
                rpath, rname = ref.split("::", 1)
                if path == rpath and (name == rname or ("[" not in rname and name.startswith(rname + "["))):
                    hits[tid] = res
            elif ref.endswith(".py"):
                if path == ref:
                    hits[tid] = res
            elif path.startswith(ref.rstrip("/") + "/"):
                hits[tid] = res
    if not hits:
        return None
    failed = [(t, m) for t, (o, m) in hits.items() if o == "failed"]
    xfail = [(t, m) for t, (o, m) in hits.items() if o == "xfail"]
    passed = sum(1 for o, _ in hits.values() if o == "passed")
    short = lambda t: t.split("::", 1)[1]
    if failed:
        return "FAIL", f"{len(failed)} of {len(hits)} failed: " + "; ".join(
            f"{short(t)}: {m}" if m else short(t) for t, m in failed[:5])
    if xfail and not passed:
        return "FAIL", "known issue: " + "; ".join(f"{short(t)}: {m}" for t, m in xfail[:5])
    if xfail:
        return "PASS", f"{passed} passed; {len(xfail)} known issue(s): " + ", ".join(short(t) for t, _ in xfail[:5])
    if passed:
        return "PASS", f"{passed} test(s) passed"
    return "SKIPPED", "all tests skipped"


# ---------------------------------------------------------------- evaluation results
def read_eval(arg: str | None) -> tuple[dict, str]:
    if not arg:
        return {}, ""
    if arg == "latest":
        runs = sorted(REPORTS.glob("*/results.csv"), key=lambda p: p.stat().st_mtime)
        if not runs:
            sys.exit(f"no evaluation run in {REPORTS}")
        path = runs[-1]
    else:
        path = Path(arg)
        if path.is_dir():
            path = path / "results.csv"
    rows = {}
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows[r["id"]] = r
    return rows, str(path.relative_to(ROOT) if path.is_relative_to(ROOT) else path)


def eval_details(r: dict) -> str:
    bits = []
    if r.get("score"):
        bits.append(f"score {float(r['score']):.0%}")
    if r.get("numbers_expected") and r["numbers_expected"] != "0":
        bits.append(f"numbers {r['numbers_found']}/{r['numbers_expected']}")
    for key in ("notes", "facts_missed"):
        if r.get(key):
            bits.append(r[key])
    if r.get("caveats_missed"):
        bits.append("no caveat: " + r["caveats_missed"])
    return "; ".join(bits)[:500]


# ---------------------------------------------------------------- workbook
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--junit", help="pytest --junitxml file")
    ap.add_argument("--eval", help="evaluation results.csv, its folder, or 'latest'")
    ap.add_argument("--workbook", default=str(WORKBOOK))
    args = ap.parse_args(argv)
    if not args.junit and not args.eval:
        ap.error("give --junit and/or --eval")

    junit = read_junit(Path(args.junit)) if args.junit else {}
    evals, eval_src = read_eval(args.eval)
    today = dt.date.today().isoformat()

    wb = load_workbook(args.workbook)
    ws = wb["Test Cases"]
    hdr = {c.value: c.column for c in ws[1]}
    col_type, col_where = hdr["Type"], hdr["Existing test / where"]
    base = ws.max_column if "Result" not in hdr else hdr["Result"] - 1
    c_res, c_date, c_det = base + 1, base + 2, base + 3
    for col, title, width in ((c_res, "Result", 14), (c_date, "Run date", 11), (c_det, "Details", 60)):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font, cell.fill = WHITE, HEAD
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[cell.column_letter].width = width

    counts = defaultdict(int)
    for r in range(2, ws.max_row + 1):
        tc = str(ws.cell(r, 1).value or "")
        if not tc:
            continue
        old = ws.cell(r, c_res).value
        result = details = None
        date = today
        qid = tc[3:] if re.match(r"TC-(LEN|MFG|LQ)-", tc) else None
        if qid:
            if qid in evals:
                e = evals[qid]
                result, details = e["verdict"], eval_details(e) + f" [{eval_src}]"
        elif ws.cell(r, col_type).value != "AI eval" and junit:
            refs = TEST_REF.findall(str(ws.cell(r, col_where).value or ""))
            got = result_for_refs(refs, junit) if refs else None
            if got and "xfail" in str(ws.cell(r, col_where).value) and "known issue" in got[1]:
                # The case IS the known issue: report it as failing.
                got = ("FAIL", got[1] if got[1].startswith("known issue") else
                       "known issue: " + got[1].split("known issue(s): ", 1)[-1])
            if got:
                result, details = got
        if result is None:
            if old and not str(old).startswith("Not run"):
                counts[str(old).upper()] += 1  # keep an earlier or hand-entered result
                continue
            is_ai = qid or ws.cell(r, col_type).value == "AI eval"
            result, details, date = (NEEDS_AI if is_ai else NOT_AUTOMATED), "", None
        ws.cell(r, c_res, value=result)
        ws.cell(r, c_date, value=date)
        ws.cell(r, c_det, value=details)
        for col in (c_res, c_date, c_det):
            ws.cell(r, col).font = FONT
            ws.cell(r, col).alignment = Alignment(vertical="top", wrap_text=True,
                                                  horizontal="center" if col != c_det else "left")
        counts[result.upper() if not result.startswith("Not run") else result] += 1

    last = ws.max_row
    rng = f"{ws.cell(2, c_res).column_letter}2:{ws.cell(last, c_res).column_letter}{last}"
    ws.conditional_formatting = type(ws.conditional_formatting)()  # rebuilt below with the sheet's own rules
    _reapply_sheet_formatting(ws, hdr, last)
    for word, fill in (("PASS", GREEN), ("Pass", GREEN), ("FAIL", RED), ("Fail", RED), ("ERROR", RED),
                       ("PARTIAL", AMBER), ("SKIPPED", GREY), (NOT_AUTOMATED, GREY), (NEEDS_AI, GREY)):
        ws.conditional_formatting.add(rng, CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))
    dv = DataValidation(type="list", allow_blank=True,
                        formula1=f'"PASS,FAIL,PARTIAL,ERROR,SKIPPED,{NOT_AUTOMATED},{NEEDS_AI}"')
    ws.add_data_validation(dv)
    dv.add(rng)
    ws.auto_filter.ref = f"A1:{ws.cell(1, c_det).column_letter}{last}"

    _summary_block(wb["Summary"], rng, today, args.junit, eval_src)
    wb.save(args.workbook)

    order = ["PASS", "PARTIAL", "FAIL", "ERROR", "SKIPPED", NEEDS_AI, NOT_AUTOMATED]
    print("Recorded in", Path(args.workbook).name + ":", ", ".join(f"{k} {counts[k]}" for k in order if counts[k]))
    fails = [(ws.cell(r, 1).value, ws.cell(r, c_det).value) for r in range(2, last + 1)
             if ws.cell(r, c_res).value in ("FAIL", "ERROR")]
    for tc, det in fails:
        print(f"  {tc}: {str(det)[:150]}")
    return 0


def _reapply_sheet_formatting(ws, hdr, last):
    """Colour rules of the original sheet (Automated?, Status and Run in
    this cycle columns)."""
    import cycle
    if cycle.COLUMN in hdr:
        cycle.add_rules(ws, ws.cell(1, hdr[cycle.COLUMN]).column_letter, last)
    auto = ws.cell(1, hdr["Automated?"]).column_letter
    status = ws.cell(1, hdr["Status"]).column_letter
    for word, fill in (("Yes", GREEN), ("Partly", AMBER), ("No", RED)):
        ws.conditional_formatting.add(f"{auto}2:{auto}{last}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))
    for word, fill in (("Passing", GREEN), ("Known bug", RED), ("Blocked by bug", RED),
                       ("Not automated", AMBER), ("Ready - not yet run", AMBER)):
        ws.conditional_formatting.add(f"{status}2:{status}{last}", CellIsRule(operator="equal", formula=[f'"{word}"'], fill=fill))


def _summary_block(ws, rng, today, junit, eval_src):
    label = "LAST TEST RUN (Test Cases > Result)"
    start = next((r for r in range(1, ws.max_row + 1) if ws.cell(r, 1).value == label), None)
    if start is None:
        start = ws.max_row + 2
    for r in range(start, start + 12):  # clear an earlier block
        for c in (1, 2):
            ws.cell(r, c).value = None
    src = ", ".join(s for s in (Path(junit).name if junit else "", eval_src) if s)
    rows = [(label, None), ("Recorded on", today), ("From", src)]
    tc = f"'Test Cases'!{rng}"
    for name, crit in (("PASS", "PASS"), ("FAIL", "FAIL"), ("PARTIAL (question answers)", "PARTIAL"),
                       ("ERROR (no answer)", "ERROR"), ("SKIPPED", "SKIPPED"),
                       ("Not run - needs AI run", NEEDS_AI), ("Not run - check by hand", NOT_AUTOMATED)):
        rows.append((name, f'=COUNTIF({tc},"{crit}")'))
    for i, (a, b) in enumerate(rows):
        ws.cell(start + i, 1, value=a).font = BOLD if i == 0 else FONT
        ws.cell(start + i, 2, value=b).font = FONT


if __name__ == "__main__":
    sys.exit(main())
