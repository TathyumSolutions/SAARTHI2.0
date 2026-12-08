"""Scores, query status and pass rules.

Scores: each evaluator gives 0-1; a stage score is the weighted mean of its
evaluators; the query score is the weighted mean of its stages (a stage
weighs the sum of its evaluators' weights). Skipped and not-applicable
evaluators are left out.

Query status - code checks the numbers, the judge checks the intent; where
they disagree a person should look:

    rule-based        LLM judge          status
    pass              pass               PASS
    pass              partial or fail    REVIEW (numbers right, logic questioned)
    partial or fail   pass               REVIEW (the judge accepts a different answer)
    partial           partial            PARTIAL
    fail (or mixed)   fail (or mixed)    FAIL
    any critical evaluator fails         FAIL
    pipeline or evaluator error          ERROR (excluded from scores)
    only one family attached             that family's result

Query pass rule (suite): no critical evaluator fails and the score is at
least min_score (0.8). Run pass rule: at least min_pass_rate (90%) of the
queries that did not error pass.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from .verdict import ERROR, FAIL, PARTIAL, PASS, SCORED

DEFAULT_RULES = {"min_score": 0.8, "no_critical_fail": True, "min_pass_rate": 0.9, "min_kappa": None}
Q_PASS, Q_PARTIAL, Q_REVIEW, Q_FAIL, Q_ERROR, Q_SKIPPED = "PASS", "PARTIAL", "REVIEW", "FAIL", "ERROR", "SKIPPED"
STATUSES = (Q_PASS, Q_PARTIAL, Q_REVIEW, Q_FAIL, Q_ERROR, Q_SKIPPED)


def rules_of(suite_rules: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = dict(DEFAULT_RULES)
    for k, v in (suite_rules or {}).items():
        if k in out and v is not None and v != "":
            out[k] = v
    return out


def family_status(results: List[Dict[str, Any]]) -> Optional[str]:
    scored = [r["status"] for r in results if r["status"] in SCORED]
    if not scored:
        return None
    if FAIL in scored:  # worst of the family
        return FAIL
    if PARTIAL in scored:
        return PARTIAL
    return PASS


def combine(rule: Optional[str], llm: Optional[str]) -> str:
    to_q = {PASS: Q_PASS, PARTIAL: Q_PARTIAL, FAIL: Q_FAIL}
    if rule is None and llm is None:
        return Q_SKIPPED
    if rule is None:
        return to_q[llm]
    if llm is None:
        return to_q[rule]
    if rule == PASS and llm == PASS:
        return Q_PASS
    if rule == PASS or llm == PASS:
        return Q_REVIEW
    if rule == PARTIAL and llm == PARTIAL:
        return Q_PARTIAL
    return Q_FAIL


def _wmean(pairs) -> Optional[float]:
    pairs = [(s, w) for s, w in pairs if s is not None and w > 0]
    total = sum(w for _, w in pairs)
    return round(sum(s * w for s, w in pairs) / total, 4) if total else None


def score_query(verdicts: List[Dict[str, Any]], *, pipeline_error: Optional[str] = None,
                suite_rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """{"status", "score", "passed", "reason", "stage_scores", "critical_failed",
    "rule_status", "llm_status", "errors"}"""
    rules = rules_of(suite_rules)
    errors = [v for v in verdicts if v["status"] == ERROR]
    by_stage = defaultdict(list)
    for v in verdicts:
        if v["status"] in SCORED and v.get("score") is not None:
            by_stage[v["stage"]].append(v)
    stage_scores = {}
    for stage, items in by_stage.items():
        stage_scores[stage] = {"score": _wmean((v["score"], v["weight"]) for v in items),
                               "weight": sum(v["weight"] for v in items),
                               "status": family_status(items)}
    score = _wmean((s["score"], s["weight"]) for s in stage_scores.values())
    critical = [v for v in verdicts if v.get("severity") == "critical" and v["status"] == FAIL]
    rule_status = family_status([v for v in verdicts if v["family"] == "rule"])
    llm_status = family_status([v for v in verdicts if v["family"] != "rule"])

    if pipeline_error:
        status, reason = Q_ERROR, f"pipeline error: {pipeline_error[:200]}"
    elif errors:
        status, reason = Q_ERROR, f"evaluator error: {errors[0]['name']}: {errors[0]['reasons'][:160]}"
    elif critical:
        status, reason = Q_FAIL, f"critical evaluator failed: {critical[0]['name']}"
    else:
        status = combine(rule_status, llm_status)
        reason = {
            Q_PASS: "all evaluators pass" if rule_status and llm_status else "passes",
            Q_REVIEW: ("numbers right, logic questioned" if rule_status == PASS
                       else "the judge accepts a different answer"),
            Q_PARTIAL: "partly right",
            Q_FAIL: "fails",
            Q_SKIPPED: "no evaluator applied",
        }[status]
        if status == Q_FAIL:
            worst = next((v for v in verdicts if v["status"] == FAIL), None)
            if worst:
                reason = f"{worst['name']}: {(worst['issues'] or [worst['reasons']])[0]}"[:300]
    passed = None
    if status not in (Q_ERROR, Q_SKIPPED):
        passed = bool((not rules["no_critical_fail"] or not critical)
                      and score is not None and score >= float(rules["min_score"]) - 1e-9)
    return {"status": status, "score": score, "passed": passed, "reason": reason,
            "stage_scores": stage_scores, "critical_failed": [v["name"] for v in critical],
            "rule_status": rule_status, "llm_status": llm_status,
            "errors": [{"name": v["name"], "stage": v["stage"], "reason": v["reasons"]} for v in errors]}


def summarise_run(results: List[Dict[str, Any]], suite_rules: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """results: [{"status", "score", "passed", "verdicts", "stage_scores", "cost_usd", "duration_ms",
    "config_index", "row_id", "repetition", "reason"}] -> run summary."""
    rules = rules_of(suite_rules)
    counted = [r for r in results if r["status"] not in (Q_ERROR, Q_SKIPPED)]
    passed = [r for r in counted if r.get("passed")]
    pass_rate = round(len(passed) / len(counted), 4) if counted else None
    status_counts = {s: sum(1 for r in results if r["status"] == s) for s in STATUSES}

    stage_acc = defaultdict(list)
    ev_acc = defaultdict(list)
    heat = defaultdict(list)  # (stage, evaluator) -> scores
    reasons = defaultdict(int)
    for r in results:
        for stage, s in (r.get("stage_scores") or {}).items():
            if s.get("score") is not None:
                stage_acc[stage].append(s["score"])
        for v in r.get("verdicts") or []:
            key = (v.get("evaluator_id"), v["name"], v["stage"], v["family"])
            if v["status"] in SCORED:
                ev_acc[key].append(v)
                heat[(v["stage"], v["name"])].append(v["score"] or 0.0)
            if v["status"] == FAIL:
                for issue in (v.get("issues") or [v.get("reasons")])[:2]:
                    reasons[_reason_bucket(v, issue)] += 1

    per_evaluator = []
    for (eid, name, stage, fam), vs in ev_acc.items():
        per_evaluator.append({"evaluator_id": eid, "name": name, "stage": stage, "family": fam, "runs": len(vs),
                              "pass_rate": round(sum(1 for v in vs if v["status"] == PASS) / len(vs), 4),
                              "mean_score": round(sum(v["score"] or 0 for v in vs) / len(vs), 4)})
    per_evaluator.sort(key=lambda e: (e["pass_rate"], e["mean_score"]))
    costs = sorted(float(r.get("cost_usd") or 0) for r in results)
    durations = sorted(int(r.get("duration_ms") or 0) for r in results)

    def pct(values, q):
        if not values:
            return None
        return values[min(len(values) - 1, int(round(q * (len(values) - 1))))]

    by_config = defaultdict(list)
    for r in results:
        by_config[r.get("config_index", 0)].append(r)
    configs = {}
    for idx, rs in by_config.items():
        c = [r for r in rs if r["status"] not in (Q_ERROR, Q_SKIPPED)]
        configs[idx] = {"items": len(rs), "pass_rate": round(sum(1 for r in c if r.get("passed")) / len(c), 4) if c else None,
                        "mean_score": _mean([r["score"] for r in c if r.get("score") is not None]),
                        "cost_usd": round(sum(float(r.get("cost_usd") or 0) for r in rs), 6)}

    stability = _stability(results)
    return {
        "items": len(results), "counted": len(counted), "pass_rate": pass_rate,
        "passed": (pass_rate is not None and pass_rate >= float(rules["min_pass_rate"]) - 1e-9),
        "mean_score": _mean([r["score"] for r in counted if r.get("score") is not None]),
        "status_counts": status_counts,
        "stage_scores": {k: _mean(v) for k, v in stage_acc.items()},
        "per_evaluator": per_evaluator,
        "heatmap": [{"stage": k[0], "evaluator": k[1], "mean_score": _mean(v), "n": len(v)} for k, v in heat.items()],
        "top_failure_reasons": [{"reason": k, "count": n} for k, n in sorted(reasons.items(), key=lambda x: -x[1])[:10]],
        "cost": {"total_usd": round(sum(costs), 6), "p50": pct(costs, 0.5), "p90": pct(costs, 0.9)},
        "latency_ms": {"p50": pct(durations, 0.5), "p90": pct(durations, 0.9), "max": durations[-1] if durations else None},
        "by_config": configs,
        "stability": stability,
        "rules": rules,
    }


def _mean(values) -> Optional[float]:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 4) if values else None


_BUCKETS = [
    ("missing table", "wrong or missing table"), ("missing date filter", "missing period filter"),
    ("not in the data", "unverified figure"), ("unverifiable", "unverified figure"),
    ("refus", "wrong refusal"), ("row count", "wrong row count"), ("unmatched column", "result mismatch"),
    ("no column matched", "result mismatch"), ("missing:", "expected item missing"),
    ("banned", "banned text present"), ("pii", "PII exposed"), ("latency", "too slow"), ("over", "over a limit"),
]


def _reason_bucket(v: Dict[str, Any], issue: str) -> str:
    text = str(issue or "").casefold()
    for needle, bucket in _BUCKETS:
        if needle in text:
            return bucket
    return v["name"]


def _stability(results) -> Optional[Dict[str, Any]]:
    """Share of (question, configuration) groups whose repetitions all got
    the same status - only when a run has repetitions."""
    groups = defaultdict(list)
    for r in results:
        groups[(r.get("row_id"), r.get("config_index", 0))].append(r["status"])
    repeated = [g for g in groups.values() if len(g) > 1]
    if not repeated:
        return None
    stable = sum(1 for g in repeated if len(set(g)) == 1)
    return {"groups": len(repeated), "stable": stable, "rate": round(stable / len(repeated), 4)}


def sample_size_note(n: int, delta: float) -> Optional[str]:
    """A warning when a pass-rate difference is within the noise for n questions
    (two-proportion, rough 95% margin ≈ 1.96·sqrt(2·0.25/n))."""
    if not n:
        return "No questions to compare."
    margin = 1.96 * (0.5 / n) ** 0.5
    if abs(delta) < margin:
        return (f"With {n} questions a pass-rate difference under about {margin:.0%} can be chance; "
                f"this one is {abs(delta):.0%}. Add questions or repetitions before relying on it.")
    return None
