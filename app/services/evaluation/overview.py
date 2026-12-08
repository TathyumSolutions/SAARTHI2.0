"""The Overview tab: latest pass rate per suite and its trend, scores by
stage, the most failing evaluators, judge agreement, this month's spend and
recent runs."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict

from . import runner
from .stages import STAGE_BY_KEY


def build(scope) -> Dict[str, Any]:
    from app.models.evaluation import EvalEvaluator, EvalRun, EvalSuite

    runs = (EvalRun.query.filter_by(scope_key=scope.key).order_by(EvalRun.id.desc()).limit(200).all())
    finished = [r for r in runs if r.summary and r.status in ("completed", "stopped")]
    suites = {s.id: s for s in EvalSuite.query.filter_by(scope_key=scope.key).all()}

    by_suite = defaultdict(list)
    for r in finished:
        by_suite[r.suite_id].append(r)
    suite_cards = []
    for sid, rs in by_suite.items():
        latest = rs[0]
        trend = [{"run_id": r.id, "at": r.created_at.isoformat() if r.created_at else None,
                  "pass_rate": (r.summary or {}).get("pass_rate")} for r in reversed(rs[:12])]
        prev = rs[1] if len(rs) > 1 else None
        pr = (latest.summary or {}).get("pass_rate")
        ppr = (prev.summary or {}).get("pass_rate") if prev else None
        suite_cards.append({"suite_id": sid, "name": suites[sid].name if sid in suites else f"Suite {sid}",
                            "latest_run_id": latest.id, "pass_rate": pr, "passed": latest.passed,
                            "delta": round(pr - ppr, 4) if pr is not None and ppr is not None else None,
                            "trend": trend})

    latest_run = finished[0] if finished else None
    stage_scores = []
    failing = []
    if latest_run:
        s = latest_run.summary or {}
        stage_scores = [{"stage": k, "name": STAGE_BY_KEY.get(k, {}).get("name", k), "score": v}
                        for k, v in (s.get("stage_scores") or {}).items()]
        order = {st: i for i, st in enumerate(STAGE_BY_KEY)}
        stage_scores.sort(key=lambda x: order.get(x["stage"], 99))
        failing = [e for e in (s.get("per_evaluator") or []) if e["pass_rate"] < 1][:8]

    judges = []
    for ev in EvalEvaluator.query.filter(EvalEvaluator.family == "llm", EvalEvaluator.archived.is_(False),
                                         EvalEvaluator.calibration.isnot(None)).all():
        if (ev.is_builtin or ev.scope_key == scope.key) and ev.calibration:
            c = ev.calibration
            judges.append({"evaluator_id": ev.id, "name": ev.name, "kappa": c.get("kappa"),
                           "accuracy": c.get("accuracy"), "rows": c.get("rows"), "measured_at": c.get("measured_at")})
    judges.sort(key=lambda j: (j["kappa"] if j["kappa"] is not None else -1))

    budget = runner.budget_for(scope.key)
    recent = [{"id": r.id, "name": r.name, "status": runner.public_status(r), "passed": r.passed,
               "pass_rate": (r.summary or {}).get("pass_rate"), "done": r.done_items, "total": r.total_items,
               "spent_usd": r.spent_usd, "trigger": r.trigger,
               "created_at": r.created_at.isoformat() if r.created_at else None} for r in runs[:10]]
    return {
        "suites": suite_cards, "latest_run_id": latest_run.id if latest_run else None,
        "stage_scores": stage_scores, "failing_evaluators": failing, "judges": judges,
        "spend": {"month_usd": round(runner.month_spend(scope.key), 4),
                  "monthly_budget_usd": budget.monthly_usd if budget else None,
                  "retention_days": budget.retention_days if budget else 180},
        "recent_runs": recent, "run_count": len(runs),
    }
