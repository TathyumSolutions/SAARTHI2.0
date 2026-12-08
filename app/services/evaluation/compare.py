"""Compare two batch runs (or two configurations of one run): per question
regressed / improved / unchanged, pass-rate deltas per evaluator and stage
(for the heatmap), and a sample-size warning when the difference could be
chance."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from .scoring import Q_ERROR, Q_FAIL, Q_PARTIAL, Q_PASS, Q_REVIEW, Q_SKIPPED, sample_size_note

RANK = {Q_PASS: 4, Q_PARTIAL: 3, Q_REVIEW: 2, Q_FAIL: 1, Q_ERROR: 0, Q_SKIPPED: None}


def _key(r) -> str:
    return str(r.row_id)


def _side(results, config_index: Optional[int]) -> Dict[str, List[Any]]:
    out = defaultdict(list)
    for r in results:
        if config_index is None or r.config_index == config_index:
            out[_key(r)].append(r)
    return out


def _agg(rs) -> Dict[str, Any]:
    """One question over its repetitions: the majority status, mean score."""
    counts = defaultdict(int)
    for r in rs:
        counts[r.status] += 1
    status = max(counts, key=lambda s: (counts[s], RANK.get(s) or -1))
    scores = [r.score for r in rs if r.score is not None]
    return {"status": status, "score": round(sum(scores) / len(scores), 4) if scores else None,
            "passed": sum(1 for r in rs if r.passed) / len(rs) >= 0.5, "question": rs[0].question,
            "reason": rs[0].reason, "result_id": rs[0].id, "route": rs[0].route}


def _evaluator_rates(results) -> Dict[tuple, Dict[str, Any]]:
    acc = defaultdict(list)
    for r in results:
        for v in r.verdicts or []:
            if v.get("status") in ("pass", "partial", "fail"):
                acc[(v.get("stage"), v.get("name"))].append(1 if v["status"] == "pass" else 0)
    return {k: {"pass_rate": sum(v) / len(v), "n": len(v)} for k, v in acc.items()}


def compare(run_a, results_a, run_b, results_b, *, config_a: Optional[int] = None,
            config_b: Optional[int] = None) -> Dict[str, Any]:
    side_a, side_b = _side(results_a, config_a), _side(results_b, config_b)
    rows, counts = [], {"regressed": 0, "improved": 0, "unchanged": 0, "only_a": 0, "only_b": 0}
    for key in sorted(set(side_a) | set(side_b), key=lambda k: (len(k), k)):
        a = _agg(side_a[key]) if key in side_a else None
        b = _agg(side_b[key]) if key in side_b else None
        if a is None or b is None:
            change = "only_a" if b is None else "only_b"
        else:
            ra, rb = RANK.get(a["status"]), RANK.get(b["status"])
            if ra is None or rb is None or ra == rb:
                delta = (b["score"] or 0) - (a["score"] or 0) if a["score"] is not None and b["score"] is not None else 0
                change = "unchanged" if abs(delta) < 0.1 else ("improved" if delta > 0 else "regressed")
            else:
                change = "improved" if rb > ra else "regressed"
        counts[change] += 1
        rows.append({"row_id": key, "question": (b or a)["question"], "a": a, "b": b, "change": change})
    order = {"regressed": 0, "improved": 1, "only_a": 2, "only_b": 3, "unchanged": 4}
    rows.sort(key=lambda r: order[r["change"]])

    def rate(side):
        qs = [_agg(v) for v in side.values()]
        counted = [q for q in qs if q["status"] not in (Q_ERROR, Q_SKIPPED)]
        return (sum(1 for q in counted if q["passed"]) / len(counted)) if counted else None, len(counted)

    rate_a, n_a = rate(side_a)
    rate_b, n_b = rate(side_b)
    delta = (rate_b - rate_a) if rate_a is not None and rate_b is not None else None

    ev_a = _evaluator_rates([r for rs in side_a.values() for r in rs])
    ev_b = _evaluator_rates([r for rs in side_b.values() for r in rs])
    heat = []
    for key in sorted(set(ev_a) | set(ev_b), key=lambda k: (str(k[0]), str(k[1]))):
        pa, pb = ev_a.get(key), ev_b.get(key)
        heat.append({"stage": key[0], "evaluator": key[1], "a": pa and round(pa["pass_rate"], 4),
                     "b": pb and round(pb["pass_rate"], 4),
                     "delta": round(pb["pass_rate"] - pa["pass_rate"], 4) if pa and pb else None})
    heat.sort(key=lambda h: (h["delta"] if h["delta"] is not None else 0))

    stage_a = (run_a.summary or {}).get("stage_scores") or {}
    stage_b = (run_b.summary or {}).get("stage_scores") or {}
    stages = [{"stage": s, "a": stage_a.get(s), "b": stage_b.get(s),
               "delta": round(stage_b[s] - stage_a[s], 4) if stage_a.get(s) is not None and stage_b.get(s) is not None else None}
              for s in sorted(set(stage_a) | set(stage_b))]

    def label(run, ci):
        cfgs = run.configs or []
        name = (cfgs[ci].get("label") or cfgs[ci].get("model_name")) if ci is not None and ci < len(cfgs) else None
        return f"#{run.id} {run.name}" + (f" · {name}" if name else "")

    return {
        "a": {"run_id": run_a.id, "label": label(run_a, config_a), "pass_rate": rate_a, "questions": n_a,
              "cost_usd": run_a.spent_usd, "versions": run_a.versions},
        "b": {"run_id": run_b.id, "label": label(run_b, config_b), "pass_rate": rate_b, "questions": n_b,
              "cost_usd": run_b.spent_usd, "versions": run_b.versions},
        "pass_rate_delta": round(delta, 4) if delta is not None else None,
        "counts": counts, "rows": rows, "heatmap": heat, "stages": stages,
        "same_dataset": run_a.dataset_id == run_b.dataset_id,
        "sample_note": sample_size_note(min(n_a, n_b), delta or 0.0) if delta is not None else None,
    }
