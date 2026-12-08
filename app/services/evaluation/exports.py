"""Exports of a run (or a simulator result): JSON for machines, Excel for
analysis, PDF for sharing. Traces are already redacted when stored."""
from __future__ import annotations

import html
import io
import json
from typing import Any, Dict, List

from .stages import STAGE_BY_KEY


def _text(value) -> str:
    """Verdict reasons are a string; older or hand-made ones may be a list."""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(x) for x in value)
    return str(value or "")


def run_payload(run, results) -> Dict[str, Any]:
    return {
        "run": {"id": run.id, "name": run.name, "status": run.status, "passed": run.passed,
                "created_at": run.created_at.isoformat() if run.created_at else None,
                "started_at": run.started_at.isoformat() if run.started_at else None,
                "finished_at": run.finished_at.isoformat() if run.finished_at else None,
                "spent_usd": run.spent_usd, "trigger": run.trigger, "configs": run.configs,
                "repetitions": run.repetitions, "versions": run.versions, "summary": run.summary},
        "results": [{"row_id": r.row_id, "config_index": r.config_index, "repetition": r.repetition,
                     "question": r.question, "route": r.route, "status": r.status, "score": r.score,
                     "passed": r.passed, "reason": r.reason, "stage_scores": r.stage_scores,
                     "verdicts": r.verdicts, "tokens": r.tokens, "cost_usd": r.cost_usd,
                     "judge_cost_usd": r.judge_cost_usd, "duration_ms": r.duration_ms, "error": r.error}
                    for r in results],
    }


def to_json(run, results) -> bytes:
    return json.dumps(run_payload(run, results), indent=2, default=str).encode("utf-8")


def to_xlsx(run, results) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    s = run.summary or {}
    rows = [("Run", f"#{run.id} {run.name}"), ("Status", run.status), ("Passed", run.passed),
            ("Pass rate", s.get("pass_rate")), ("Mean score", s.get("mean_score")),
            ("Questions scored", s.get("counted")), ("Cost (USD)", run.spent_usd),
            ("Dataset", json.dumps((run.versions or {}).get("dataset"))),
            ("Suite", json.dumps((run.versions or {}).get("suite"))),
            ("Judge model", run.judge_model), ("App commit", (run.versions or {}).get("app_commit")),
            ("Guardrail policy version", (run.versions or {}).get("guardrail_policy_version"))]
    for i, c in enumerate(run.configs or []):
        rows.append((f"Config {i + 1}", c.get("label") or c.get("model_name")))
    for k, v in rows:
        ws.append([k, v if not isinstance(v, (dict, list)) else json.dumps(v)])
    for c in ws["A"]:
        c.font = Font(bold=True)

    ws2 = wb.create_sheet("Questions")
    head = ["Row", "Config", "Rep", "Question", "Route", "Status", "Score", "Passed", "Reason", "Tokens",
            "Cost USD", "Judge USD", "Duration ms", "Error"]
    ws2.append(head)
    for r in results:
        ws2.append([r.row_id, r.config_index + 1, r.repetition, r.question, r.route, r.status, r.score, r.passed,
                    r.reason, r.tokens, r.cost_usd, r.judge_cost_usd, r.duration_ms, r.error])

    ws3 = wb.create_sheet("Evaluators")
    ws3.append(["Row", "Config", "Rep", "Stage", "Evaluator", "Family", "Severity", "Status", "Score", "Reasons"])
    for r in results:
        for v in r.verdicts or []:
            ws3.append([r.row_id, r.config_index + 1, r.repetition, v.get("stage_name") or v.get("stage"),
                        v.get("name"), v.get("family"), v.get("severity"), v.get("status"), v.get("score"),
                        _text(v.get("reasons"))[:1000]])

    ws4 = wb.create_sheet("By evaluator")
    ws4.append(["Stage", "Evaluator", "Family", "Runs", "Pass rate", "Mean score"])
    for e in s.get("per_evaluator") or []:
        ws4.append([STAGE_BY_KEY.get(e["stage"], {}).get("name", e["stage"]), e["name"], e["family"], e["runs"],
                    e["pass_rate"], e["mean_score"]])
    for sheet in (ws2, ws3, ws4):
        for c in sheet[1]:
            c.font = Font(bold=True)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _pct(v) -> str:
    return "—" if v is None else f"{v:.0%}"


def _html(run, results) -> str:
    s = run.summary or {}
    ver = run.versions or {}
    parts = [f"<h1>Evaluation run #{run.id}: {_e(run.name)}</h1>",
             f"<p>Status <b>{_e(run.status)}</b> · {'Passed' if run.passed else 'Did not pass'} · "
             f"pass rate {_pct(s.get('pass_rate'))} (needs {_pct((s.get('rules') or {}).get('min_pass_rate'))}) · "
             f"mean score {_e(s.get('mean_score'))} · cost ${run.spent_usd or 0:.4f}</p>",
             f"<p>Dataset {_e((ver.get('dataset') or {}).get('name'))} v{_e((ver.get('dataset') or {}).get('version'))}"
             f" · suite {_e((ver.get('suite') or {}).get('name'))} v{_e((ver.get('suite') or {}).get('version'))}"
             f" · judge {_e(run.judge_model or 'none')} · commit {_e((ver.get('app_commit') or '')[:10])}"
             f" · started by {_e(ver.get('started_by'))} at {_e(run.started_at)}</p>",
             "<h2>Configurations</h2><ul>"]
    for i, c in enumerate(run.configs or []):
        pr = ((s.get("by_config") or {}).get(i) or (s.get("by_config") or {}).get(str(i)) or {}).get("pass_rate")
        parts.append(f"<li>{i + 1}. {_e(c.get('label') or c.get('model_name'))} — pass rate {_pct(pr)}</li>")
    parts.append("</ul><h2>Scores by stage</h2><table><tr><th>Stage</th><th>Mean score</th></tr>")
    for k, v in (s.get("stage_scores") or {}).items():
        parts.append(f"<tr><td>{_e(STAGE_BY_KEY.get(k, {}).get('name', k))}</td><td>{_e(v)}</td></tr>")
    parts.append("</table><h2>Most failing evaluators</h2><table><tr><th>Evaluator</th><th>Stage</th><th>Pass rate</th></tr>")
    for e in (s.get("per_evaluator") or [])[:10]:
        parts.append(f"<tr><td>{_e(e['name'])}</td><td>{_e(STAGE_BY_KEY.get(e['stage'], {}).get('name', e['stage']))}</td>"
                     f"<td>{_pct(e['pass_rate'])}</td></tr>")
    parts.append("</table><h2>Top failure reasons</h2><ul>")
    for f in s.get("top_failure_reasons") or []:
        parts.append(f"<li>{_e(f['reason'])} ({f['count']})</li>")
    parts.append("</ul><h2>Questions</h2><table><tr><th>Row</th><th>Cfg</th><th>Question</th><th>Status</th>"
                 "<th>Score</th><th>Reason</th></tr>")
    for r in results[:500]:
        parts.append(f"<tr><td>{_e(r.row_id)}</td><td>{r.config_index + 1}</td><td>{_e((r.question or '')[:160])}</td>"
                     f"<td>{_e(r.status)}</td><td>{_e(r.score)}</td><td>{_e((r.reason or '')[:160])}</td></tr>")
    parts.append("</table>")
    if len(results) > 500:
        parts.append(f"<p>{len(results) - 500} more questions are in the Excel and JSON exports.</p>")
    return "".join(parts)


CSS = """
body { font-family: sans-serif; font-size: 9pt; color: #222; }
h1 { font-size: 15pt; } h2 { font-size: 11pt; margin-top: 12pt; }
table { border-collapse: collapse; width: 100%; }
th, td { border: 0.5pt solid #bbb; padding: 2pt 4pt; text-align: left; vertical-align: top; }
th { background: #eee; }
"""


def html_to_pdf(body: str) -> bytes:
    import pymupdf

    story = pymupdf.Story(html=body, user_css=CSS)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    rect = pymupdf.paper_rect("a4")
    where = rect + (36, 36, -36, -36)
    more = True
    while more:
        dev = writer.begin_page(rect)
        more, _ = story.place(where)
        story.draw(dev)
        writer.end_page()
    writer.close()
    return buf.getvalue()


def to_pdf(run, results) -> bytes:
    return html_to_pdf(_html(run, results))


def trace_pdf(result: Dict[str, Any]) -> bytes:
    """A simulator result (trace + verdicts) as a PDF."""
    trace = result.get("trace") or {}
    sc = result.get("score") or {}
    parts = [f"<h1>Simulator: {_e(trace.get('question'))}</h1>",
             f"<p>Status <b>{_e(sc.get('status'))}</b> · score {_e(sc.get('score'))} · route {_e(trace.get('route'))}"
             f" · {_e(trace.get('duration_ms'))} ms · ${trace.get('cost_usd') or 0:.4f}</p>",
             f"<p>{_e(sc.get('reason'))}</p><h2>Stages</h2><table><tr><th>Stage</th><th>Ran</th><th>ms</th><th>Detail</th></tr>"]
    for key, st in (trace.get("stages") or {}).items():
        detail = st.get("answer") or st.get("sql") or st.get("skipped_reason") or ""
        parts.append(f"<tr><td>{_e(STAGE_BY_KEY.get(key, {}).get('name', key))}</td><td>{'yes' if st.get('ran') else 'no'}</td>"
                     f"<td>{_e(st.get('duration_ms'))}</td><td>{_e(str(detail)[:300])}</td></tr>")
    parts.append("</table><h2>Evaluators</h2><table><tr><th>Stage</th><th>Evaluator</th><th>Status</th><th>Score</th><th>Reasons</th></tr>")
    for v in result.get("verdicts") or []:
        parts.append(f"<tr><td>{_e(v.get('stage_name'))}</td><td>{_e(v.get('name'))}</td><td>{_e(v.get('status'))}</td>"
                     f"<td>{_e(v.get('score'))}</td><td>{_e(_text(v.get('reasons'))[:300])}</td></tr>")
    parts.append("</table>")
    return html_to_pdf("".join(parts))


def rows_for_compare(cmp: Dict[str, Any]) -> List[List[Any]]:
    return [[r["row_id"], r["question"], (r["a"] or {}).get("status"), (r["b"] or {}).get("status"), r["change"]]
            for r in cmp["rows"]]
