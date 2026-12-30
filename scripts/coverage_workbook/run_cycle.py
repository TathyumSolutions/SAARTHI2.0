"""Run the test cases you marked Y in the coverage workbook, and record each result.

1. In docs/Saarthi_Feature_Test_Coverage.xlsx, sheet Test Cases, set
   "Run in this cycle" to Y on the cases to run (every other row stays N).
   Close the workbook.
2. Run:
       python scripts/coverage_workbook/run_cycle.py
3. For each Y row the run writes:
       Status    P passed, F failed, C cannot test
       Run date  today
       Details   why it failed or could not run; browser tests link their screenshot
   "Run in this cycle" stays Y, so the same cases run again next time until
   you set them back to N.

What a row runs, from its Test column (one test per row):
  tests/...::test_name   that pytest test (browser tests in tests/e2e, AI tests in tests/llm)
  eval:<ids>             question-bank questions asked to a running Saarthi (tests/eval/run_eval.py)
  manual:<why>           nothing: C with the reason (check it by hand)

Settings, read from .env (or the environment):
  OPENAI_API_KEY                 AI tests (tests/llm) use OPENAI_MINI_MODEL with it;
                                 or SAARTHI_TEST_MODEL + that model's key
  EVAL_BASE_URL                  running Saarthi for question-bank cases
  EVAL_EMAIL, EVAL_PASSWORD      an account with the demo sources (tests/eval/README.md)
  EVAL_MODEL                     model for question-bank cases (default SAARTHI_TEST_MODEL or OPENAI_MINI_MODEL)

Options:
  --select F43,TC-F02-04   set these features / cases to Y first (no need to open Excel)
  --dry-run                show what would run; change nothing
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import os
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT)]

import cycle  # noqa: E402
import record_results as rr  # noqa: E402
import results  # noqa: E402
from openpyxl import load_workbook  # noqa: E402

REPORTS = ROOT / "tests" / "cycle_reports"


def load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env", override=False)
    except ImportError:
        pass


def run_pytest(refs: list[str], out_dir: Path) -> dict:
    if not refs:
        return {}
    runnable = [r for r in refs if (ROOT / r.split("::")[0]).is_file()]
    if not runnable:
        return {}
    junit = out_dir / "pytest-results.xml"
    print(f"Running {len(runnable)} test(s) with pytest ...", flush=True)
    subprocess.run([sys.executable, "-m", "pytest", *runnable, "-q", "-rs", "-p", "no:cacheprovider",
                    "--disable-warnings", f"--junitxml={junit}"], cwd=ROOT)
    return rr.read_junit(junit) if junit.exists() else {}


def eval_config() -> tuple[dict | None, str]:
    base = os.getenv("EVAL_BASE_URL") or "http://localhost:5000"
    cfg = {"base_url": base, "email": os.getenv("EVAL_EMAIL"), "password": os.getenv("EVAL_PASSWORD"),
           "model": os.getenv("EVAL_MODEL") or os.getenv("SAARTHI_TEST_MODEL")
           or ((os.getenv("OPENAI_MINI_MODEL") or os.getenv("OPENAI_MODEL")) if os.getenv("OPENAI_API_KEY") else None)}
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


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workbook", default=str(rr.WORKBOOK))
    ap.add_argument("--select", help="features or case ids to set to Y first, e.g. F43,F62,TC-F02-04")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    load_env()

    wb = load_workbook(args.workbook)
    ws = wb["Test Cases"]
    cols = results.columns(ws)
    if args.select:
        wanted = {s.strip().upper() for s in args.select.split(",") if s.strip()}
        for r in range(2, ws.max_row + 1):
            if {str(ws.cell(r, 1).value or "").upper(), str(ws.cell(r, 2).value or "").upper()} & wanted:
                ws.cell(r, cols[cycle.COLUMN], value="Y")

    picked = [(r, str(ws.cell(r, 1).value or ""), str(ws.cell(r, cols["Test"]).value or "").strip())
              for r in range(2, ws.max_row + 1)
              if str(ws.cell(r, cols[cycle.COLUMN]).value or "N").strip().upper() == "Y"]
    if not picked:
        print(f"No test case is marked Y in '{cycle.COLUMN}'. Set Y on the cases to run (or use --select F43,F62).")
        return 0
    refs = sorted({t for _, _, t in picked if t.startswith("tests/")})
    ids = sorted({i for _, _, t in picked if t.startswith("eval:") for i in results.eval_ids(t)})
    print(f"{len(picked)} case(s) selected: {len(refs)} pytest test(s), {len(ids)} bank question(s).")
    if args.dry_run:
        for _, case, test in picked:
            print(f"  {case}: {test}")
        return 0

    out_dir = REPORTS / dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True, exist_ok=True)
    junit = run_pytest(refs, out_dir)
    eval_rows, eval_why = run_eval(ids, out_dir)

    today = dt.date.today().isoformat()
    counts, lines = Counter(), []
    for r, case, test in picked:
        mark, details = results.verdict(test, junit, eval_rows)
        if test.startswith("eval:") and eval_why:
            details = eval_why.replace("CANNOT TEST: ", "")
        results.write(ws, r, cols, mark, details, today, test)
        counts[mark] += 1
        lines.append((case, test, mark, details))
    with open(out_dir / "cycle_results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Test case", "Test", "Status", "Details"])
        w.writerows(lines)
    try:
        wb.save(args.workbook)
        saved = f"Saved in {Path(args.workbook).name} (Test Cases, column Status)."
    except PermissionError:
        saved = (f"Could not save {Path(args.workbook).name}: close it in Excel and run again. "
                 f"The results are also in {out_dir / 'cycle_results.csv'}")
    print()
    for case, _, mark, details in lines:
        if mark != "P":
            print(f"  {mark}  {case}: {details[:160]}")
    print(f"\nThis cycle: P {counts['P']} passed, F {counts['F']} failed, C {counts['C']} cannot test.")
    print(saved)
    return 1 if counts["F"] else 0


if __name__ == "__main__":
    sys.exit(main())
