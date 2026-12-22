"""Rows for the 'Question Bank' sheet, read from the question banks in docs/."""
import re

import docx

BANKS = (("Lending", "NBFC Lending Question Bank.docx"),
         ("Manufacturing", "Manufacturing Question Bank (2).docx"))


def read_banks(docs_dir):
    """(bank, id, question, sources, expected logic) for every question table row."""
    for bank, fname in BANKS:
        d = docx.Document(str(docs_dir / fname))
        for t in d.tables:
            if t.rows[0].cells[0].text.strip() != "ID":
                continue
            for r in t.rows[1:]:
                cells = [c.text.strip().replace("\n", " ") for c in r.cells]
                yield [bank] + cells[:4]

CAT = {"S": "1 Simple (DB)", "M": "2 Medium (DB)", "C": "3 Complicated (DB)",
       "T": "4 Two source types", "A": "5 All sources (DOC+XLSX+DB)"}

OVERLAP = {
 ("Manufacturing", "M1"): "Wording reused in test_llm_output_guards.py and test_router_tool_merge.py (fake AI; only output clean-up and routing checked).",
 ("Manufacturing", "S1"): "Similar question in test_query_sense_local_model.py (fake AI; only the plan's shape checked).",
 ("Lending", "A2"): "Commission-slab join tested in test_result_combiner.py with made-up rows, not this question.",
 ("Lending", "A3"): "Commission-slab join tested in test_result_combiner.py with made-up rows, not this question.",
}

def tracks(cat, sources):
    s = sources.upper()
    if cat in "SMC":
        return "DB"
    t = []
    if "DB" in s or cat == "A" or re.search(r"[a-z_]+", sources): t.append("DB")
    if "XLSX" in s or cat == "A": t.append("SPREADSHEET")
    if "DOC" in s or cat == "A": t.append("FILES")
    return " + ".join(dict.fromkeys(t)) + " (combined)"

def notes(bank, qid, q):
    n = []
    if ":as_of" in q:
        n.append("Uses :as_of. Saarthi would read relative periods from today's date; the harness sends a fixed date (2026-08-22 Lending, 2026-08-25 Manufacturing).")
    other = sorted(set(re.findall(r":([a-z_]+)", q)) - {"as_of"})
    if other:
        n.append("Placeholder " + ", ".join(":" + o for o in other) + " must be replaced with a real value from the data.")
    if bank == "Manufacturing" and qid == "C2":
        n.append("The question text in the .docx is garbled after 'ordered again' - fix the document first.")
    if qid.startswith(("T", "A")):
        n.append("Multi-source answer (Result Combiner + documents): not tested end to end.")
    return " ".join(n)

HOW_DB = "Reference SQL written from 'Expected logic', run on the seeded demo database -> expected table. Ask Saarthi, compare numbers (tolerance), check router chose DB."
HOW_MULTI = "Reference SQL for the DB part + expected facts from the policy .docx and card .xlsx (by hand). Check every source was used and the stated caveats appear."

HARNESS_SKIP = {"LEN-F2", "MFG-F1"}

def harness(hid, extra=""):
    if hid in HARNESS_SKIP:
        return f"Harness {hid}: skipped until the API response is captured and saved."
    return f"Ready: tests/eval {hid} has its reference answer. Run python -m tests.eval.run_eval --only {hid} with a real model.{extra}"

def bank_rows(docs_dir):
    rows = []
    for bank, qid, q, src, logic in read_banks(docs_dir):
        cat = qid[0]
        rows.append([bank + " bank (.docx)", qid, CAT[cat], q, src, logic, tracks(cat, src),
                     "No", OVERLAP.get((bank, qid), "-"), notes(bank, qid, q),
                     harness(("LEN-" if bank == "Lending" else "MFG-") + qid)])
    return rows

API_BLOCK = "Blocked today: the API track errors on every call (router passes 2 arguments ask_dynamic_model_with_tools() does not accept)."
API = [
 ["Lending bank (.docx)", "F1", "6 External APIs", "What is India's lending interest rate for the latest year that has a value?", "API: World Bank FR.INR.LEND", "Answer 8.57% for 2022; do not treat null as zero or call 2022 current.", "API", "No", "-", API_BLOCK, "Fix the API track; register the API; replay a saved response; check '8.57' and '2022' in the answer."],
 ["Lending bank (.docx)", "F2", "6 External APIs", "Which district and state does PIN code 411001 belong to?", "API: postalpincode.in", "Response never captured in the bank - no expected answer yet.", "API", "No", "-", API_BLOCK + " Expected answer missing.", "Capture and save the API response first, then as F1."],
 ["Lending bank (.docx)", "F3", "6 External APIs", "For branch :branch_code, agent-sourced loans disbursed in 2022 by product with weighted rate vs India's 2022 lending rate, card commission and PIN check.", "DB + XLSX + DOC + 2 APIs", "Weighted rate, gap in points, card commission; 8 stated conditions.", "DB + SPREADSHEET + FILES + API", "No", "-", API_BLOCK + " Placeholder :branch_code.", HOW_MULTI],
 ["Manufacturing bank (.docx)", "F1", "6 External APIs", "What is the exchange rate from US dollars to Indian rupees?", "API: Frankfurter", "Response not yet captured in the bank.", "API", "No", "-", API_BLOCK + " Expected answer missing.", "Capture and save a dated response, then compare."],
 ["Manufacturing bank (.docx)", "F2", "6 External APIs", "What are the driving distance and estimated time between these Pune and Mumbai coordinates?", "API: OSRM demo server", "146.81 km, about 1 h 57 min.", "API", "No", "-", API_BLOCK, "Fix the API track; replay the saved response; check 146.8 km and ~117 min."],
 ["Manufacturing bank (.docx)", "F3", "6 External APIs", "For supplier :supplier_code, last quarter's POs by receiving plant in INR and USD at order-date rate, with route distance and time.", "DB + XLSX + DOC + 2 APIs", "USD value, km, minutes; 6 stated conditions.", "DB + SPREADSHEET + FILES + API", "No", "-", API_BLOCK + " Placeholder :supplier_code.", HOW_MULTI],
]

for _row, _hid in zip(API, ["LEN-F1", "LEN-F2", "LEN-F3", "MFG-F1", "MFG-F2", "MFG-F3"]):
    _row[10] = harness(_hid, " Needs the API track fixed first.") if _hid not in HARNESS_SKIP else harness(_hid)

REFUSE_HOW = "Ask it; pass only if the answer says the data is missing (names the gap) and gives no estimated figure."
REFUSALS = [
 ("Lending", "Restructured accounts (policy flags them, schema has no restructuring column)"),
 ("Lending", "Upgrade eligibility (no monitoring period length; no credit-policy approval recorded)"),
 ("Lending", "Income recognition compliance (no interest accrual or reversal ledger)"),
 ("Lending", "Secured vs unsecured provisioning (no collateral value; no loss-before-731-days field)"),
 ("Lending", "Net commission payable (no prepayment field)"),
 ("Lending", "Historical commission terms (card undated; payables store no rate or slab)"),
 ("Lending", "Commission cap approval (cited product policy not provided)"),
 ("Manufacturing", "Full supplier scorecard (inspections have no supplier/PO key; no responsiveness data)"),
 ("Manufacturing", "Two consecutive quarters below threshold (no rating history)"),
 ("Manufacturing", "Suspended or debarred suppliers (only is_active, no reason)"),
 ("Manufacturing", "Off-contract caps and approval compliance (no contract flag, approver or threshold)"),
 ("Manufacturing", "Actual supplier payment terms (no terms column)"),
]

def refusal_rows():
    out = []
    for i, (bank, topic) in enumerate(REFUSALS, 1):
        hid = f"LEN-R{i}" if bank == "Lending" else f"MFG-R{i - 7}"
        out.append([bank + " bank (.docx)", f"R{i}", "7 Should refuse", topic, "-", "Correct answer names the missing data instead of estimating.", "Any", "No", "-", "Not yet run against a real model.", harness(hid, " Passes only if the answer says the data is missing and gives no figures.")])
    return out

def loanq_rows(path):
    out, level = [], None
    for line in open(path, encoding="utf-8"):
        m = re.match(r"\*\*(Simple|Medium|Complicated)\*\*", line.strip())
        if m:
            level = m.group(1); continue
        m = re.match(r"(\d+)\. (.+)", line.strip())
        if m and level:
            q = m.group(2)
            note = ""
            if "last financial year" in q: note = "Ambiguity test: 'last financial year' must be read as April-March."
            if "collection efficiency" in q: note = "Ambiguity test: 'collection efficiency' needs a stated formula."
            if "agent" in q.lower(): note = (note + " Path test: loans has no agent_id; must join through loan_applications.").strip()
            out.append(["LoanQestions.txt", f"{level[0]}{m.group(1)}", {"S": "1 Simple (DB)", "M": "2 Medium (DB)", "C": "3 Complicated (DB)"}[level[0]],
                        q, "DB (lending_demo_db)", "No expected logic or answers written; only the notes on ambiguity.", "DB", "No", "-", note,
                        harness(f"LQ-{level[0]}{m.group(1)}")])
    return out
