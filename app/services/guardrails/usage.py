"""
Guardrail token usage: what each check costs, per tenant.

EngineRunner.note_usage() collects one entry per check run during a
request (tokens scanned, LLM tokens for AI judges, time taken); record()
adds them to the daily rollup in GuardrailUsage. summary() turns the
rollup into the figures on Governance > Security Guardrails: per check,
per engine and per provider family, as totals and per-question averages.

Token figures for rule-based and cloud checks are the text sent or
scanned, estimated at 4 characters a token; cloud services bill by their
own units (characters or text records), shown on the screen alongside.
Writes are best-effort: a metering failure never affects the answer.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List

QUESTIONS = "__questions__"


def record(scope_key: str, entries: List[Dict[str, Any]]) -> None:
    if not entries:
        return
    buckets: Dict[tuple, Dict[str, int]] = defaultdict(lambda: {"calls": 0, "tokens_in": 0, "tokens_out": 0,
                                                                 "latency_ms": 0})
    for e in entries:
        engine = str(e.get("engine") or "builtin").replace(" (fallback)", "")[:40]
        b = buckets[(str(e.get("check"))[:50], str(e.get("stage"))[:10], engine)]
        b["calls"] += 1
        b["tokens_in"] += int(e.get("tokens_in") or 0)
        b["tokens_out"] += int(e.get("tokens_out") or 0)
        b["latency_ms"] += int(e.get("latency_ms") or 0)
    buckets[(QUESTIONS, "all", "all")]["calls"] += 1
    try:
        from app import db
        from app.models.guardrail_usage import GuardrailUsage
        today = date.today()
        for (check, stage, engine), b in buckets.items():
            row = GuardrailUsage.query.filter_by(scope_key=scope_key, day=today, check_name=check,
                                                 stage=stage, engine=engine).first()
            if row is None:
                row = GuardrailUsage(scope_key=scope_key, day=today, check_name=check, stage=stage, engine=engine,
                                     calls=0, tokens_in=0, tokens_out=0, latency_ms_total=0)
                db.session.add(row)
            row.calls = (row.calls or 0) + b["calls"]
            row.tokens_in = (row.tokens_in or 0) + b["tokens_in"]
            row.tokens_out = (row.tokens_out or 0) + b["tokens_out"]
            row.latency_ms_total = (row.latency_ms_total or 0) + b["latency_ms"]
            row.updated_at = datetime.utcnow()
        db.session.commit()
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not record guardrail usage: {e}")
        try:
            from app import db
            db.session.rollback()
        except Exception:
            pass


def summary(scope_key: str, days: int = 30) -> Dict[str, Any]:
    """{"days", "questions", "checks": [{check, stage, engine, calls, tokens_in, tokens_out,
    avg_latency_ms, per_question_in, per_question_out}], "by_engine": {...}, "totals": {...}}"""
    from app.models.guardrail_usage import GuardrailUsage
    since = date.today() - timedelta(days=max(1, days) - 1)
    rows = GuardrailUsage.query.filter(GuardrailUsage.scope_key == scope_key, GuardrailUsage.day >= since).all()
    questions = sum(r.calls for r in rows if r.check_name == QUESTIONS)
    agg: Dict[tuple, Dict[str, int]] = defaultdict(lambda: {"calls": 0, "tokens_in": 0, "tokens_out": 0, "latency": 0})
    for r in rows:
        if r.check_name == QUESTIONS:
            continue
        a = agg[(r.check_name, r.stage, r.engine)]
        a["calls"] += r.calls or 0
        a["tokens_in"] += r.tokens_in or 0
        a["tokens_out"] += r.tokens_out or 0
        a["latency"] += r.latency_ms_total or 0
    per_q = max(questions, 1)
    checks, by_engine = [], defaultdict(lambda: {"calls": 0, "tokens_in": 0, "tokens_out": 0})
    for (check, stage, engine), a in sorted(agg.items()):
        checks.append({"check": check, "stage": stage, "engine": engine, "calls": a["calls"],
                       "tokens_in": a["tokens_in"], "tokens_out": a["tokens_out"],
                       "avg_latency_ms": round(a["latency"] / a["calls"]) if a["calls"] else 0,
                       "per_question_in": round(a["tokens_in"] / per_q, 1),
                       "per_question_out": round(a["tokens_out"] / per_q, 1)})
        for key in ("calls", "tokens_in", "tokens_out"):
            by_engine[engine][key] += a[key]
    totals = {"tokens_in": sum(c["tokens_in"] for c in checks), "tokens_out": sum(c["tokens_out"] for c in checks)}
    totals["per_question_in"] = round(totals["tokens_in"] / per_q, 1)
    totals["per_question_out"] = round(totals["tokens_out"] / per_q, 1)
    return {"days": days, "questions": questions, "checks": checks, "by_engine": dict(by_engine), "totals": totals}
