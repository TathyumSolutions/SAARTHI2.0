"""Question-bank test cases, generated from tests/eval catalogue + expected answers."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.eval.catalogue_io import all_questions, load_expected, render_question

FEATURE = {"1": "F16", "2": "F16", "3": "F16", "4": "F21", "5": "F21", "6": "F19", "7": "F15"}
SRC_NAME = {"lending": "NBFC Lending bank", "manufacturing": "Manufacturing bank", "loan_questions": "LoanQestions.txt"}

def _fmt(v):
    if isinstance(v, float):
        return f"{v:,.2f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    return str(v)

def expected_text(name, q):
    parts = []
    if q.get("expect_sources"):
        parts.append("Uses: " + ", ".join(q["expect_sources"]) + ".")
    exp = load_expected(name).get("questions", {}).get(q["id"], {})
    for ref in q.get("reference") or []:
        if ref.get("role") in ("info", "alternative"):
            continue
        r = exp.get(ref["name"])
        if not r:
            continue
        cols = r["columns"]
        show = [c for c in cols if c in (ref.get("text_keys") or [])] or [cols[0]]
        show += [c for c in ref.get("keys") or [] if c not in show]
        idx = [cols.index(c) for c in show]
        rows = r["rows"][:3]
        if not rows:
            parts.append("Correct answer: none found.")
            continue
        body = "; ".join(", ".join(f"{cols[i]} {_fmt(row[i])}" for i in idx) for row in rows)
        more = f" (+{r['row_count'] - 3} more rows)" if r["row_count"] > 3 else ""
        parts.append(f"{ref['name']}: {body}{more}.")
    for f in q.get("facts") or []:
        parts.append("States: " + f["label"] + ".")
    if q.get("expect_refusal"):
        parts.append("Says the data is missing; gives no figures.")
    if q.get("scorable") is False:
        parts.append("No expected answer yet.")
    return " ".join(parts)

def question_cases():
    rows = []
    for name, cat, q in all_questions():
        c = str(q.get("category", ""))
        if q.get("scorable") is False:
            status, auto = "Skipped - no expected answer", "No"
        elif c.startswith("6"):
            status, auto = "Blocked by bug", "Partly"
        else:
            status, auto = "Ready - not yet run", "Partly"
        rows.append((q["id"], FEATURE.get(c[:1], "F16"), SRC_NAME[name] + " - " + c, render_question(cat, q, with_preamble=False),
                     f"python -m tests.eval.run_eval --only {q['id']} (demo data connected, real model)",
                     expected_text(name, q), "AI eval", "P1" if c[:1] in "12345" else "P2", auto,
                     f"tests/eval/catalogue/{name}.yaml", status))
    return rows

if __name__ == "__main__":
    for r in question_cases()[:4] + question_cases()[-2:]:
        print(r[0], "|", r[3][:60], "|", r[5][:300]); print()
