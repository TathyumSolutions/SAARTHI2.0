"""Turns test results into the Status (P / F / C) and Details of one row of
the Test Cases sheet. Used by record_results.py (every row, from a pytest
run you already did) and run_cycle.py (the rows marked Y, after running them).
"""
from __future__ import annotations

import re
from pathlib import Path

from openpyxl.styles import Alignment, Font

import cycle
import record_results as rr

ROOT = Path(__file__).resolve().parents[2]
SHOTS = ROOT / "tests" / "e2e" / "artifacts"
NEEDS_AI = ("C", "Needs a real AI model: put OPENAI_API_KEY in .env (gpt-4o-mini is used), "
                 "then run this case with run_cycle.py.")
NEEDS_EVAL = ("C", "Needs a real AI model and a running Saarthi with the demo data "
                   "(OPENAI_API_KEY, EVAL_BASE_URL in .env; see tests/eval/README.md).")
FONT = Font(name="Arial", size=10)
LINK = Font(name="Arial", size=10, color="0563C1", underline="single")


def screenshot_for(test: str) -> Path | None:
    """The screenshot a browser test saved (tests/e2e/conftest.py names it
    after the test, so a parametrised test has one per variant: the first)."""
    if not test.startswith("tests/e2e/") or "::" not in test:
        return None
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", test.split("::", 1)[1])[:120]
    exact = SHOTS / f"{name}.png"
    if exact.exists():
        return exact
    variants = sorted(SHOTS.glob(f"{name}_*.png"))
    return variants[0] if variants else None


_QUESTIONS: list | None = None


def eval_ids(test: str) -> list[str]:
    """Question ids for eval:all, eval:category=1,2 or eval:LEN-S1,MFG-S1."""
    global _QUESTIONS
    sel = test.split(":", 1)[1].strip()
    if not (sel == "all" or sel.startswith("category=")):
        return [i for i in re.split(r"[,\s]+", sel) if i]
    if _QUESTIONS is None:
        import sys
        sys.path.insert(0, str(ROOT))
        from tests.eval.run_eval import all_questions
        _QUESTIONS = [q for _, _, q in all_questions(None)]
    if sel == "all":
        return [q["id"] for q in _QUESTIONS]
    cats = [c.strip() for c in sel.split("=", 1)[1].split(",") if c.strip()]
    return [q["id"] for q in _QUESTIONS if any(str(q.get("category", "")).startswith(c + " ") for c in cats)]


def verdict(test: str, junit: dict, eval_rows: dict | None = None) -> tuple[str, str]:
    """P / F / C and the reason for one row's Test value."""
    test = (test or "").strip()
    if not test or test == "-":
        return "C", "No automated test for this case yet: check it by hand."
    if test.startswith("manual:"):
        return "C", "Check by hand: " + test.split(":", 1)[1].strip()
    if test.startswith("eval:"):
        if not eval_rows:
            return NEEDS_EVAL
        ids = eval_ids(test)
        if not eval_rows or not ids or any(i not in eval_rows for i in ids):
            return NEEDS_EVAL
        bad = [f"{i} {eval_rows[i].get('verdict')}: {rr.eval_details(eval_rows[i])}"
               for i in ids if eval_rows[i].get("verdict") != "PASS"]
        return ("F", "; ".join(bad)[:900]) if bad else ("P", f"{len(ids)} question(s) passed")
    got = rr.result_for_refs([test], junit)
    if got is None:
        if test.startswith("tests/llm/"):
            return NEEDS_AI
        return "C", "This test did not run in this run (not selected, or the file could not be loaded)."
    result, detail = got
    if result == "SKIPPED":
        reasons = sorted({m for t, (o, m) in junit.items() if o == "skipped" and rr.result_for_refs([test], {t: (o, m)})})
        reason = "; ".join(reasons) or detail
        if test.startswith("tests/llm/"):
            return NEEDS_AI
        return "C", reason.replace("CANNOT TEST: ", "")
    if result == "PASS":
        return "P", "Passed" + (f" ({detail})" if "known issue" in detail else "")
    return "F", detail.replace("1 of 1 failed: ", "")


def write(ws, row: int, cols: dict, mark: str, details: str, run_date: str, test: str,
          keep_shots: Path | None = None) -> None:
    """Fill Status, Run date and Details of one row. Details links the
    browser test's screenshot when there is one (tests/e2e/artifacts is not
    in git: keep_shots copies it to a folder that is, such as docs/test_screenshots)."""
    import os
    import shutil
    ws.cell(row, cols["Status"], value=mark)
    ws.cell(row, cols["Run date"], value=run_date)
    cell = ws.cell(row, cols["Details"])
    shot = screenshot_for(test)
    if shot is not None:
        if keep_shots is not None:
            keep_shots.mkdir(parents=True, exist_ok=True)
            shot = Path(shutil.copy2(shot, keep_shots / shot.name))
        rel = Path(os.path.relpath(shot, ROOT / "docs"))
        cell.value = (details + " | " if details and details != "Passed" else "") + f"Screenshot: {rel.as_posix()}"
        cell.hyperlink = rel.as_posix()
        cell.font = LINK
    else:
        cell.value = details[:1000]
        cell.hyperlink = None
        cell.font = FONT
    for col in (cols["Status"], cols["Run date"]):
        ws.cell(row, col).font = FONT
        ws.cell(row, col).alignment = Alignment(horizontal="center", vertical="top")
    cell.alignment = Alignment(vertical="top", wrap_text=True)


def columns(ws) -> dict:
    hdr = {c.value: c.column for c in ws[1]}
    need = ("Test", cycle.COLUMN, "Status", "Run date", "Details")
    lacking = [h for h in need if h not in hdr]
    if lacking:
        raise SystemExit(f"The Test Cases sheet lacks {lacking}: rebuild it with python scripts/coverage_workbook/build.py")
    return hdr
