"""Run the test cases you picked in the coverage workbook, and mark each one.

1. In docs/Saarthi_Feature_Test_Coverage.xlsx, sheet Test Cases, set
   "Run in this cycle" (column L) to Y on the cases to run. Every other row
   stays N. Close the workbook.
2. Run:
       python scripts/coverage_workbook/run_cycle.py
3. Each Y becomes:
       P  passed
       F  failed            (Details says which test and why)
       C  cannot test       (Details says why: no automated test yet, no AI
                             model or key in .env, Saarthi not running ...)
   Result, Run date and Details are filled in too. Rows set to N, P, F or C
   are not touched, so a later cycle can pick other rows (or set F back to Y
   to try a fix).

What a selected case runs, from its "Existing test / where" column:
  - tests/...                pytest: a file, a folder, or file::test
                             (browser tests in tests/e2e, AI tests in tests/llm)
  - eval:all, eval:category=4, eval:LEN-S1,MFG-S1
                             question-bank questions asked to a running Saarthi
                             (tests/eval/run_eval.py)
  - a bank question case (TC-LEN-.., TC-MFG-.., TC-LQ-..) asks that question.
A case with several parts passes only when every part passes; if any part
could not run it is C.

Settings, read from .env (or the environment):
  SAARTHI_TEST_MODEL + its key   AI tests in tests/llm (see tests/llm/conftest.py)
  EVAL_BASE_URL                  running Saarthi for question-bank cases
  EVAL_EMAIL, EVAL_PASSWORD      an account with the demo sources (tests/eval/README.md)
  EVAL_MODEL                     model for question-bank cases (default SAARTHI_TEST_MODEL)

Options:
  --select F43,TC-F02-04   set these features / cases to Y first (no need to open Excel)
  --also F                 run rows marked F (or C) too, as well as Y
  --dry-run                show what would run; change nothing
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import re
import socket
import subprocess
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

import cycle  # noqa: E402
import record_results as rr  # noqa: E402
from openpyxl import load_workbook  # noqa: E402
from openpyxl.styles import Alignment  # noqa: E402

REPORTS = ROOT / "tests" / "cycle_reports"
QUESTION_CASE = re.compile(r"^TC-((?:LEN|MFG|LQ)-[\w-]+)$")
EVAL_REF = re.compile(r"\beval:([\w,=\- ]+)")
RESULT_WORD = {"P": "PASS", "F": "FAIL", "C": "CANNOT TEST"}


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    except ImportError:
        pass


# ---------------------------------------------------------------- what each case runs
def plan_for(case_id: str, where: str, all_questions: list[dict]) -> dict:
    """{'pytest': [refs], 'eval': [question ids]} for one case."""
    plan = {"pytest": [], "eval": []}
    m = QUESTION_CASE.match(case_id)
    if m:  # a bank question: ask it (its "where" names the catalogue file, not a test)
        plan["eval"].append(m.group(1))
        return plan
    plan["pytest"] = [r for r in rr.TEST_REF.findall(where or "") if not r.startswith("tests/eval/catalogue")]
    for sel in EVAL_REF.findall(where or ""):
        sel = sel.strip()
        if sel.startswith("all"):
            plan["eval"] += [q["id"] for q in all_questions]
        elif sel.startswith("category="):
            cats = [c.strip() for c in sel.split("=", 1)[1].split(",") if c.strip()]
            plan["eval"] += [q["id"] for q in all_questions
                             if any(str(q.get("category", "")).startswith(c + " ") for c in cats)]
        else:
            plan["eval"] += [i.strip() for i in sel.split(",") if i.strip()]
    return plan


def questions() -> list[dict]:
    from tests.eval.run_eval import all_questions
    return [q for _, _, q in all_questions(None)]


# ---------------------------------------------------------------- pytest part
def run_pytest(refs: list[str], out_dir: Path) -> tuple[dict, dict]:
    """Returns (junit results, {ref: reason} for refs that matched no test)."""
    if not refs:
        return {}, {}
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         *sorted({r.split("::")[0] for r in refs if (ROOT / r.split("::")[0]).exists()})],
        cwd=ROOT, capture_output=True, text=True)
    ids = {line.strip() for line in collected.stdout.splitlines() if "::" in line}
    fake = {i: ("passed", "") for i in ids}
    missing, runnable = {}, []
    for ref in refs:
        if not (ROOT / ref.split("::")[0]).exists():
            missing[ref] = f"test file {ref.split('::')[0]} not found"
        elif rr.result_for_refs([ref], fake) is None:
            missing[ref] = f"no test {ref} collected"
        else:
            runnable.append(ref)
    if not runnable:
        return {}, missing
    junit = out_dir / "pytest-results.xml"
    print(f"Running pytest on {len(runnable)} reference(s) ...", flush=True)
    subprocess.run([sys.executable, "-m", "pytest", *runnable, "-q", "-rs", "-p", "no:cacheprovider", "--disable-warnings",
                    f"--junitxml={junit}"], cwd=ROOT)
    return (rr.read_junit(junit) if junit.exists() else {}), missing


def pytest_verdict(refs: list[str], junit: dict, missing: dict) -> tuple[str, str]:
    """P / F / C for one case's pytest part."""
    notes, verdicts = [], []
    present = [r for r in refs if r not in missing]
    for r in refs:
        if r in missing:
            verdicts.append("C")
            notes.append(missing[r])
    if present:
        got = rr.result_for_refs(present, junit)
        if got is None:
            verdicts.append("C"); notes.append("tests did not run (see the pytest output)")
        else:
            result, detail = got
            if result == "SKIPPED":
                reasons = {m for t, (o, m) in junit.items() if o == "skipped" and rr.result_for_refs(present, {t: (o, m)})}
                verdicts.append("C"); notes.append("; ".join(sorted(reasons)) or detail)
            else:
                skipped = [m for t, (o, m) in junit.items() if o == "skipped" and rr.result_for_refs(present, {t: (o, m)})]
                verdicts.append("P" if result == "PASS" else "F")
                notes.append(detail + (f"; {len(skipped)} skipped: {sorted(set(skipped))[0]}" if skipped else ""))
    return combine(verdicts), "; ".join(n for n in notes if n)


# ---------------------------------------------------------------- question-bank part
def eval_config() -> tuple[dict | None, str]:
    base = os.getenv("EVAL_BASE_URL") or "http://localhost:5000"
    cfg = {"base_url": base, "email": os.getenv("EVAL_EMAIL"), "password": os.getenv("EVAL_PASSWORD"),
           "model": os.getenv("EVAL_MODEL") or os.getenv("SAARTHI_TEST_MODEL")}
    lacking = [name for name, key in (("EVAL_EMAIL", "email"), ("EVAL_PASSWORD", "password"),
                                      ("EVAL_MODEL or SAARTHI_TEST_MODEL", "model")) if not cfg[key]]
    if lacking:
        return None, "CANNOT TEST: question-bank run needs " + ", ".join(lacking) + " in .env"
    parsed = urlparse(base)
    try:
        socket.create_connection((parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)), timeout=3).close()
    except OSError:
        return None, f"CANNOT TEST: Saarthi is not running at {base} (start it, or set EVAL_BASE_URL)"
    return cfg, ""


def run_eval(ids: list[str], out_dir: Path) -> tuple[dict, str]:
    """Returns ({question id: results.csv row}, reason if none could run)."""
    if not ids:
        return {}, ""
    cfg, why = eval_config()
    if cfg is None:
        return {}, why
    print(f"Asking Saarthi {len(ids)} question(s) with {cfg['model']} ...", flush=True)
    env = dict(os.environ, EVAL_PASSWORD=cfg["password"])
    proc = subprocess.run([sys.executable, "-m", "tests.eval.run_eval", "--base-url", cfg["base_url"],
                           "--email", cfg["email"], "--model", cfg["model"], "--only", ",".join(sorted(set(ids))),
                           "--out", str(out_dir / "eval")], cwd=ROOT, env=env)
    results = out_dir / "eval" / "results.csv"
    if not results.exists():
        return {}, f"CANNOT TEST: the question-bank run stopped (exit code {proc.returncode}; see its output)"
    with open(results, encoding="utf-8") as f:
        return {r["id"]: r for r in csv.DictReader(f)}, ""


def eval_verdict(ids: list[str], rows: dict, why: str) -> tuple[str, str]:
    if not ids:
        return "", ""
    if why:
        return "C", why
    verdicts, bad = [], []
    for qid in ids:
        r = rows.get(qid)
        v = (r or {}).get("verdict", "")
        if v == "PASS":
            verdicts.append("P")
        elif v == "SKIPPED" or not r:
            verdicts.append("C"); bad.append(f"{qid}: no expected answer" if r else f"{qid}: not asked")
        else:
            verdicts.append("F"); bad.append(f"{qid} {v}: {rr.eval_details(r)}")
    passed = verdicts.count("P")
    head = f"{passed}/{len(ids)} question(s) passed" if len(ids) > 1 else ("question passed" if passed else "")
    return combine(verdicts), "; ".join(x for x in [head] + bad[:5] if x)


def combine(verdicts: list[str]) -> str:
    if "F" in verdicts:
        return "F"
    if "C" in verdicts or not verdicts:
        return "C"
    return "P"


# ---------------------------------------------------------------- workbook
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workbook", default=str(rr.WORKBOOK))
    ap.add_argument("--select", help="features or case ids to set to Y first, e.g. F43,F62,TC-F02-04")
    ap.add_argument("--also", default="", help="also run rows with these marks, e.g. F or F,C")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    load_env()

    wb = load_workbook(args.workbook)
    ws = wb["Test Cases"]
    hdr = {c.value: c.column for c in ws[1]}
    if cycle.COLUMN not in hdr:
        sys.exit(f"The Test Cases sheet has no '{cycle.COLUMN}' column: rebuild it with "
                 "python scripts/coverage_workbook/build.py")
    c_flag, c_where = hdr[cycle.COLUMN], hdr["Existing test / where"]
    c_res, c_date, c_det = (hdr[h] for h in cycle.RESULT_COLUMNS)
    run_marks = {"Y"} | {m.strip().upper() for m in args.also.split(",") if m.strip()}

    if args.select:
        wanted = {s.strip().upper() for s in args.select.split(",") if s.strip()}
        for r in range(2, ws.max_row + 1):
            case, feature = str(ws.cell(r, 1).value or "").upper(), str(ws.cell(r, 2).value or "").upper()
            if case in wanted or feature in wanted:
                ws.cell(r, c_flag, value="Y")

    all_q = questions()
    picked = []  # (row, case id, plan)
    for r in range(2, ws.max_row + 1):
        if str(ws.cell(r, c_flag).value or "N").strip().upper() in run_marks:
            case = str(ws.cell(r, 1).value or "")
            picked.append((r, case, plan_for(case, str(ws.cell(r, c_where).value or ""), all_q)))
    if not picked:
        print(f"No test case is marked {'/'.join(sorted(run_marks))} in '{cycle.COLUMN}'. "
              "Set Y on the cases to run (or use --select F43,F62).")
        return 0

    refs = sorted({ref for _, _, p in picked for ref in p["pytest"]})
    ids = sorted({q for _, _, p in picked for q in p["eval"]})
    print(f"{len(picked)} case(s) selected: {len(refs)} pytest reference(s), {len(ids)} bank question(s).")
    if args.dry_run:
        for _, case, p in picked:
            print(f"  {case}: pytest {p['pytest'] or '-'}; questions {p['eval'][:6] or '-'}"
                  + (" ..." if len(p["eval"]) > 6 else ""))
        return 0

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = REPORTS / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    junit, missing = run_pytest(refs, out_dir)
    eval_rows, eval_why = run_eval(ids, out_dir)

    today = dt.date.today().isoformat()
    counts, lines = defaultdict(int), []
    for r, case, plan in picked:
        parts = []
        if plan["pytest"]:
            parts.append(pytest_verdict(plan["pytest"], junit, missing))
        if plan["eval"]:
            parts.append(eval_verdict(plan["eval"], eval_rows, eval_why))
        if parts:
            mark = combine([v for v, _ in parts])
            details = " | ".join(d for _, d in parts if d)
        else:
            mark, details = "C", "No automated test for this case yet: check it by hand and type P or F."
        ws.cell(r, c_flag, value=mark)
        ws.cell(r, c_res, value=RESULT_WORD[mark])
        ws.cell(r, c_date, value=today)
        ws.cell(r, c_det, value=details[:1000])
        for col in (c_flag, c_res, c_date, c_det):
            ws.cell(r, col).font = rr.FONT
            ws.cell(r, col).alignment = Alignment(vertical="top", wrap_text=True,
                                                  horizontal="left" if col == c_det else "center")
        counts[mark] += 1
        lines.append((case, mark, details))

    with open(out_dir / "cycle_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Test case", cycle.COLUMN, "Details"])
        w.writerows(lines)

    last = ws.max_row
    cycle.add_rules(ws, ws.cell(1, c_flag).column_letter, last)
    try:
        wb.save(args.workbook)
        saved = f"Saved in {Path(args.workbook).name} (Test Cases, column {ws.cell(1, c_flag).column_letter})."
    except PermissionError:
        saved = (f"Could not save {Path(args.workbook).name}: close it in Excel and run again. "
                 f"The results are also in {out_dir / 'cycle_results.csv'}")

    print()
    for case, mark, details in lines:
        if mark != "P":
            print(f"  {mark}  {case}: {details[:160]}")
    print(f"\nThis cycle: P {counts['P']} passed, F {counts['F']} failed, C {counts['C']} cannot test.")
    print(saved)
    print(f"Reports: {out_dir.relative_to(ROOT) if out_dir.is_relative_to(ROOT) else out_dir}")
    return 1 if counts["F"] else 0


if __name__ == "__main__":
    sys.exit(main())
