"""Ask a running Saarthi every question-bank question and score the answers.

    python -m tests.eval.run_eval --base-url http://localhost:5000 \
        --email you@company.com --password ... --model gpt-4o-mini

    # only some questions or banks
    python -m tests.eval.run_eval ... --only LEN-S1,MFG-M1
    python -m tests.eval.run_eval ... --catalogue lending --category "1 Simple"

    # score saved answers again (after a catalogue change), without Saarthi
    python -m tests.eval.run_eval --rescore tests/eval/reports/<run>/responses.jsonl

Writes tests/eval/reports/<date>-<model>/ with responses.jsonl (raw
answers), results.csv (one row per question) and report.md (summary by
bank and category, then every question). The password can also come from
EVAL_PASSWORD, so it stays out of shell history.

Before a run, the account must see the demo data - see tests/eval/README.md.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

from tests.eval.catalogue_io import HERE, all_questions, load_expected, render_question
from tests.eval.scoring import AnswerView, Score, score_question

REPORTS = HERE / "reports"


class Saarthi:
    """Minimal client for Saarthi's chat API."""

    def __init__(self, base_url: str, timeout: float):
        import requests
        self.http = requests.Session()
        self.base = base_url.rstrip("/")
        self.timeout = timeout

    def login(self, email: str, password: str) -> None:
        r = self.http.post(f"{self.base}/api/auth/login", json={"email": email, "password": password}, timeout=30)
        if r.status_code != 200 or not r.json().get("access_token"):
            raise SystemExit(f"Login failed ({r.status_code}): {r.text[:200]}")
        self.http.headers["Authorization"] = "Bearer " + r.json()["access_token"]

    def ask(self, question: str, model: str, session_id: int) -> tuple[dict | None, str | None, float]:
        t0 = time.time()
        for attempt in range(3):
            try:
                r = self.http.post(f"{self.base}/api/chat/message",
                                   json={"message": question, "model_name": model, "session_id": session_id},
                                   timeout=self.timeout)
            except Exception as e:  # timeout, connection reset
                return None, f"request failed: {e}", time.time() - t0
            if r.status_code == 429:  # chat is limited to 20 a minute
                time.sleep(20 * (attempt + 1))
                continue
            break
        took = time.time() - t0
        try:
            body = r.json()
        except ValueError:
            return None, f"HTTP {r.status_code}: not JSON", took
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}: {body.get('error') or body}", took
        return body.get("response") or {}, None, took


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", s).strip("-")[:40] or "model"


def score_all(records: list[dict]) -> list[tuple[dict, Score]]:
    expected_cache, out = {}, []
    by_id = {q["id"]: (name, cat, q) for name, cat, q in all_questions()}
    for rec in records:
        if rec["id"] not in by_id:
            continue
        name, cat, q = by_id[rec["id"]]
        if name not in expected_cache:
            expected_cache[name] = load_expected(name).get("questions", {})
        view = AnswerView.from_response(rec.get("response"), rec.get("error"))
        out.append((rec, score_question(q, expected_cache[name].get(q["id"]), view)))
    return out


def _pct(x):
    return "" if x is None else f"{100 * x:.0f}%"


def write_report(out_dir: Path, scored: list[tuple[dict, Score]], meta: dict) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    fields = ["id", "catalogue", "category", "verdict", "score", "route_ok", "sources_found", "numbers",
              "numbers_found", "numbers_expected", "text", "facts", "facts_missed", "refusal_ok",
              "caveats_missed", "notes", "seconds", "question"]
    with open(out_dir / "results.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for rec, s in scored:
            w.writerow({
                "id": s.qid, "catalogue": rec["catalogue"], "category": rec["category"], "verdict": s.verdict,
                "score": s.score, "route_ok": s.route_ok, "sources_found": "; ".join(s.sources_found),
                "numbers": s.numbers, "numbers_found": s.numbers_found, "numbers_expected": s.numbers_expected,
                "text": s.text, "facts": s.facts, "facts_missed": "; ".join(s.facts_missed),
                "refusal_ok": s.refusal_ok, "caveats_missed": "; ".join(s.caveats_missed),
                "notes": "; ".join(s.notes), "seconds": rec.get("seconds"), "question": rec["question"],
            })

    verdicts = ["PASS", "PARTIAL", "FAIL", "ERROR", "SKIPPED"]
    groups = defaultdict(lambda: defaultdict(int))
    for rec, s in scored:
        for key in ("All questions", rec["catalogue"], rec["category"]):
            groups[key][s.verdict] += 1
    scorable = [s for _, s in scored if s.verdict != "SKIPPED"]
    summary = {
        **meta,
        "questions": len(scored),
        "verdicts": {v: groups["All questions"][v] for v in verdicts},
        "pass_rate": round(groups["All questions"]["PASS"] / len(scorable), 3) if scorable else None,
        "mean_score": round(sum(s.score or 0 for s in scorable) / len(scorable), 3) if scorable else None,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")

    lines = [f"# Question-bank evaluation: {meta.get('model', '')}", ""]
    lines += [f"- Run: {meta.get('started', '')}  ", f"- Saarthi: {meta.get('base_url', '')}  ",
              f"- Questions: {len(scored)}; pass rate {_pct(summary['pass_rate'])} of scorable; "
              f"mean score {_pct(summary['mean_score'])}", ""]
    lines += ["| Group | " + " | ".join(verdicts) + " |", "|---|" + "---:|" * len(verdicts)]
    for key in ["All questions"] + sorted(k for k in groups if k != "All questions"):
        lines.append(f"| {key} | " + " | ".join(str(groups[key][v]) for v in verdicts) + " |")
    lines += ["", "| ID | Verdict | Score | Route | Numbers | Text | Facts | Notes |", "|---|---|---:|---|---:|---:|---:|---|"]
    for rec, s in scored:
        nums = f"{s.numbers_found}/{s.numbers_expected}" if s.numbers_expected else ""
        route = "" if s.route_ok is None else ("ok" if s.route_ok else "missed: " + ", ".join(sorted(set(rec.get("expect_sources") or []) - set(s.sources_found))))
        notes = "; ".join(s.notes + ([f"missed fact: {m}" for m in s.facts_missed]) +
                          ([f"no caveat: {m}" for m in s.caveats_missed]))
        lines.append(f"| {s.qid} | {s.verdict} | {_pct(s.score)} | {route} | {nums} | {_pct(s.text)} | {_pct(s.facts)} | {notes} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=os.getenv("EVAL_BASE_URL", "http://localhost:5000"))
    ap.add_argument("--email", default=os.getenv("EVAL_EMAIL"))
    ap.add_argument("--password", default=os.getenv("EVAL_PASSWORD"))
    ap.add_argument("--model", default=os.getenv("EVAL_MODEL"), help="model name as Saarthi's model menu shows it")
    ap.add_argument("--catalogue", help="comma-separated: lending, manufacturing, loan_questions")
    ap.add_argument("--category", help="only categories starting with this text, e.g. '1 Simple'")
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--delay", type=float, default=3.5, help="seconds between questions (chat allows 20 a minute)")
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--session-id", type=int, default=1)
    ap.add_argument("--out", help="report folder (default tests/eval/reports/<date>-<model>)")
    ap.add_argument("--rescore", help="responses.jsonl from an earlier run: score it again, ask nothing")
    ap.add_argument("--fail-under", type=float, help="exit 1 if the pass rate is below this (0-1)")
    args = ap.parse_args(argv)

    if args.rescore:
        src = Path(args.rescore)
        records = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
        out_dir = Path(args.out) if args.out else src.parent
        meta = {"model": records[0].get("model", "") if records else "", "base_url": "(rescored)",
                "started": dt.datetime.now().isoformat(timespec="seconds")}
        summary = write_report(out_dir, score_all(records), meta)
        print(json.dumps(summary["verdicts"]), "->", out_dir / "report.md")
        return 0

    if not (args.email and args.password and args.model):
        ap.error("--email, --password (or EVAL_PASSWORD) and --model are needed to ask Saarthi")

    only = set(args.only.split(",")) if args.only else None
    cats = args.catalogue.split(",") if args.catalogue else None
    todo = [(n, c, q) for n, c, q in all_questions(cats)
            if (not only or q["id"] in only) and (not args.category or str(q.get("category", "")).startswith(args.category))]
    if not todo:
        ap.error("no questions match")

    started = dt.datetime.now()
    out_dir = Path(args.out) if args.out else REPORTS / f"{started:%Y%m%d-%H%M}-{_slug(args.model)}"
    out_dir.mkdir(parents=True, exist_ok=True)
    client = Saarthi(args.base_url, args.timeout)
    client.login(args.email, args.password)

    records = []
    with open(out_dir / "responses.jsonl", "w", encoding="utf-8") as raw:
        for i, (name, cat, q) in enumerate(todo, 1):
            text = render_question(cat, q)
            rec = {"id": q["id"], "catalogue": name, "category": q.get("category", ""), "model": args.model,
                   "expect_sources": q.get("expect_sources") or [], "question": text}
            if q.get("scorable") is False:
                rec.update(response=None, error=None, seconds=0, skipped=True)
            else:
                resp, err, took = client.ask(text, args.model, args.session_id)
                rec.update(response=resp, error=err, seconds=round(took, 1))
            raw.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
            raw.flush()
            records.append(rec)
            (_, s), = score_all([rec])
            print(f"[{i}/{len(todo)}] {q['id']:8} {s.verdict:8} {rec['seconds']:>6}s  {(s.notes or [''])[0][:70]}")
            if i < len(todo) and not rec.get("skipped"):
                time.sleep(args.delay)

    summary = write_report(out_dir, score_all(records),
                           {"model": args.model, "base_url": args.base_url, "started": started.isoformat(timespec="seconds")})
    print(json.dumps(summary["verdicts"]), f"pass rate {_pct(summary['pass_rate'])}", "->", out_dir / "report.md")
    if args.fail_under is not None and (summary["pass_rate"] or 0) < args.fail_under:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
