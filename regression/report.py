"""Writes a run's results as Markdown (for people) and JSON (for diffs)."""
import datetime
import json
from collections import Counter
from pathlib import Path

REPORT_DIR = Path(__file__).resolve().parent / "reports"


def _cell(text, limit=160) -> str:
    text = " ".join(str(text or "").split()).replace("|", "\\|")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def write_report(run: dict, report_dir: Path = REPORT_DIR) -> tuple:
    """run = {"started", "model", "domains": {domain: {"stage": [...], "pipeline": [...]}}}"""
    report_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    json_path = report_dir / f"regression-{stamp}.json"
    md_path = report_dir / f"regression-{stamp}.md"
    json_path.write_text(json.dumps(run, indent=1, default=str), encoding="utf-8")

    lines = [f"# Saarthi question-bank regression - {run['started']}", ""]
    if run.get("model"):
        lines += [f"Model: `{run['model']}`" + (f" - judge: `{run['judge_model']}`" if run.get("judge_model") else " - no judge"), ""]
    for domain, parts in run["domains"].items():
        lines += [f"## {domain}", ""]
        if parts.get("pipeline"):
            results = parts["pipeline"]
            counts = Counter(r.get("status", r["verdict"]["status"]) for r in results)
            lines += ["### Pipeline answers", "",
                      "Each answer's SQL is executed independently and its rows compared with the executed "
                      "reference (**Exec**); the LLM judge reviews intent and logic (**Judge**). REVIEW = they disagree.",
                      "",
                      "Summary: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
                      "| ID | Category | Final | Exec | Judge | Why | Rows (exp/got) | Time s |",
                      "|---|---|---|---|---|---|---|---|"]
            for r in results:
                v, j = r["verdict"], r.get("judge") or {}
                judge = j.get("verdict") or (f"error: {j['error']}" if j.get("error") else "-")
                lines.append(f"| {r['id']} | {r['category']} | {r.get('status', v['status'])} | {v['status']} | "
                             f"{_cell(judge, 40)} | {_cell(r.get('status_reason', v['detail']))} | "
                             f"{v.get('expected_rows')}/{v.get('actual_rows')} | {r['outcome'].get('duration_s')} |")
            lines.append("")
            failures = [r for r in results if r.get("status", r["verdict"]["status"]) not in ("PASS", "SKIP")]
            if failures:
                lines += ["#### Details for answers that did not pass", ""]
                for r in failures:
                    v, j, ex = r["verdict"], r.get("judge") or {}, r.get("execution") or {}
                    lines += [f"**{r['id']}** ({r.get('status')}) - {_cell(r['question'], 300)}", "",
                              f"- Exec: {v['status']} - {_cell(v['detail'], 300)}"]
                    if ex.get("error"):
                        lines.append(f"- Executing its SQL: {_cell(ex['error'], 300)}")
                    for note in ex.get("notes") or []:
                        lines.append(f"- Execution note: {_cell(note, 300)}")
                    if j:
                        lines.append(f"- Judge ({j.get('model') or 'judge'}): {j.get('verdict') or j.get('error')}"
                                     + (f" - {_cell(j.get('reasoning'), 400)}" if j.get("reasoning") else ""))
                        for issue in j.get("logic_issues") or []:
                            lines.append(f"  - {_cell(issue, 300)}")
                    lines += ["", "```sql", (r["outcome"].get("sql") or "-- none").strip(), "```", ""]
        if parts.get("stage"):
            counts = Counter(s["status"] for s in parts["stage"])
            lines += ["### Stage checks (no LLM)", "",
                      "Summary: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), "",
                      "| ID | Check | Status | Detail |", "|---|---|---|---|"]
            for s in parts["stage"]:
                if s["status"] == "SKIP":
                    continue
                lines.append(f"| {s['question_id']} | {s['check']} | {s['status']} | {_cell(s['detail'])} |")
            lines.append("")
    md_path.write_text("\n".join(lines), encoding="utf-8")
    return md_path, json_path
