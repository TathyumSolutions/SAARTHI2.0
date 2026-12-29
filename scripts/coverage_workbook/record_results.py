"""Write the results of a test run into the Test Cases sheet.

    python -m pytest tests --junitxml=test-results.xml
    python scripts/coverage_workbook/record_results.py --junit test-results.xml

    # optional: also a question-bank run (real model, running Saarthi)
    python scripts/coverage_workbook/record_results.py --junit test-results.xml --eval latest

For every row it fills, from the row's Test column:
  Status    P passed, F failed, C cannot test
  Run date  today
  Details   why it failed or could not run (first error line, missing AI
            key, checked by hand ...); browser tests link their screenshot.

"Run in this cycle" is not changed. To run only the rows marked Y, use
run_cycle.py instead (it runs them and writes the same columns).
Options:
  --only-y                  write only the rows marked Y in "Run in this cycle"
  --keep-screenshots DIR    copy the browser screenshots into DIR (e.g.
                            docs/test_screenshots) so the links work for
                            anyone who opens the workbook from git
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.styles import Font

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE)]
WORKBOOK = ROOT / "docs" / "Saarthi_Feature_Test_Coverage.xlsx"
REPORTS = ROOT / "tests" / "eval" / "reports"
FONT = Font(name="Arial", size=10)
TEST_REF = re.compile(r"tests/[\w/]*?(?:\.py(?:::\w+(?:\[[^\]\s]*\])?)?|(?=[\s,]|$))")


# ---------------------------------------------------------------- pytest results
def _test_file(classname: str) -> str:
    """tests.test_x.TestThing -> tests/test_x.py (the longest prefix that is a file)."""
    parts = classname.split(".")
    for n in range(len(parts), 0, -1):
        candidate = "/".join(parts[:n]) + ".py"
        if (ROOT / candidate).is_file():
            return candidate
    return classname.replace(".", "/") + ".py"


def read_junit(path: Path) -> dict[str, tuple[str, str]]:
    """{'tests/e2e/test_x.py::test_name[param]': (outcome, message)}.
    outcome: passed, failed, xfail, skipped."""
    out = {}
    for tc in ET.parse(path).getroot().iter("testcase"):
        cls, name = tc.get("classname", ""), tc.get("name", "")
        file = tc.get("file") or _test_file(cls)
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
    import cycle
    import results
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--junit", required=True, help="pytest --junitxml file")
    ap.add_argument("--eval", help="question-bank results.csv, its folder, or 'latest'")
    ap.add_argument("--workbook", default=str(WORKBOOK))
    ap.add_argument("--only-y", action="store_true", help="only rows marked Y in Run in this cycle")
    ap.add_argument("--keep-screenshots", metavar="FOLDER",
                    help="copy browser screenshots here and link them (e.g. docs/test_screenshots)")
    args = ap.parse_args(argv)

    junit = read_junit(Path(args.junit))
    eval_rows, _ = read_eval(args.eval)
    wb = load_workbook(args.workbook)
    ws = wb["Test Cases"]
    cols = results.columns(ws)
    today = dt.date.today().isoformat()
    counts = Counter()
    for r in range(2, ws.max_row + 1):
        if args.only_y and str(ws.cell(r, cols[cycle.COLUMN]).value or "").strip().upper() != "Y":
            continue
        test = str(ws.cell(r, cols["Test"]).value or "")
        mark, details = results.verdict(test, junit, eval_rows)
        results.write(ws, r, cols, mark, details, today, test,
                      Path(args.keep_screenshots).resolve() if args.keep_screenshots else None)
        counts[mark] += 1
    try:
        wb.save(args.workbook)
    except PermissionError:
        sys.exit(f"Could not save {args.workbook}: close it in Excel and run again.")
    print(f"Recorded {sum(counts.values())} row(s): P {counts['P']}, F {counts['F']}, C {counts['C']} "
          f"in {Path(args.workbook).name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
