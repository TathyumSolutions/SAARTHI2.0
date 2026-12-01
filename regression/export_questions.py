"""Writes the full question list of every bank as one Markdown document:
each question in its tested wording, the sources it needs, the correct
answer from the reference SQL snapshot (or the facts the answer must
state), and the result of the latest --app run(s) given on the command line.

    python -m regression.export_questions --wording rewritten \
        --report regression/reports/regression-A.json --report regression/reports/regression-B.json \
        --out docs/Saarthi_Question_Bank_Tested.md
"""
import argparse
import json
from pathlib import Path

from regression.bank import available_domains, load_bank
from regression.reference import load_snapshot

CATEGORY_TITLES = {
    "simple": "Simple (one table)",
    "medium": "Medium (joins, grouping, dates)",
    "complicated": "Complicated (multi-step, windows, reconciliation)",
    "two_source": "Two source types",
    "all_sources": "All source types (database + spreadsheet + document)",
    "api": "External APIs",
    "refusal": "Should be refused (the data cannot answer them)",
}
SOURCE_NAMES = {"DB": "Database", "XLSX": "Spreadsheet", "DOC": "Policy document", "API": "External API"}
DOMAIN_TITLES = {"lending": "NBFC Lending", "manufacturing": "Manufacturing"}


def _cell(value) -> str:
    return " ".join(str(value).split()).replace("|", "\\|")


def _expected_answer(question) -> str:
    snap = load_snapshot(question.domain, question.id)
    parts = []
    if snap is not None:
        rows = snap.rows
        if not rows:
            parts.append("No rows - the correct answer is \"none\".")
        elif len(rows) == 1 and len(snap.columns) <= 6:
            parts.append(", ".join(f"{c} = {_cell(v)}" for c, v in zip(snap.columns, rows[0])))
        elif len(rows) <= 6 and len(snap.columns) <= 4:
            parts.append(f"{' / '.join(snap.columns)}: " + "; ".join(" / ".join(_cell(v) for v in r) for r in rows))
        else:
            parts.append(f"{len(rows)} rows with columns {', '.join(snap.columns)}.")
    if question.category == "refusal":
        parts.append("Say the data cannot answer this rather than invent figures.")
    if question.expected_facts:
        parts.append("Answer must state: " + ", ".join(f"\"{f}\"" for f in question.expected_facts) + ".")
    return " ".join(parts) or "-"


def _load_results(report_paths: list) -> dict:
    """(domain, id) -> verdict dict, later reports overriding earlier ones."""
    results = {}
    for path in report_paths:
        run = json.loads(Path(path).read_text(encoding="utf-8"))
        for domain, parts in run.get("domains", {}).items():
            for r in parts.get("pipeline", []):
                results[(domain, r["id"])] = {**r["verdict"], "route": r["outcome"].get("route")}
    return results


def build(wording: str, report_paths: list) -> str:
    results = _load_results(report_paths)
    lines = ["# Saarthi question bank - full questions, tested", "",
             f"Wording: **{wording}**. Every value is filled in, so each question can be pasted into the chat "
             "as it stands. Tested through the whole chat router with the demo database, Excel cards, "
             "policy documents and API connectors loaded (`python -m regression.run_regression --app "
             f"--wording {wording}`).", "",
             "Result key: PASS = right figures (and required facts); PARTIAL = some right; FAIL = wrong; "
             "ERROR = the app raised or gave up.", ""]
    for domain in available_domains():
        bank = load_bank(domain, wording)
        lines += [f"## {DOMAIN_TITLES.get(domain, domain)}", "",
                  f"Data as of {bank.params.get('as_of')} (`--scale {bank.data_scale}` demo data).", ""]
        for category, title in CATEGORY_TITLES.items():
            qs = [q for q in bank.questions if q.category == category]
            if not qs:
                continue
            lines += [f"### {title}", "", "| ID | Question | Sources | Correct answer | Result |",
                      "|---|---|---|---|---|"]
            for q in qs:
                v = results.get((domain, q.id))
                result = f"{v['status']} ({v.get('route') or '-'})" if v else "not run"
                sources = ", ".join(SOURCE_NAMES.get(s, s) for s in q.sources)
                lines.append(f"| {q.id} | {_cell(q.question)} | {sources} | {_cell(_expected_answer(q))} | {result} |")
            lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--wording", default="rewritten", choices=["original", "rewritten"])
    parser.add_argument("--report", action="append", default=[], help="JSON report of an --app run (repeatable)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    Path(args.out).write_text(build(args.wording, args.report), encoding="utf-8")
    print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
