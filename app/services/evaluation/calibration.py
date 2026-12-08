"""Calibration: how far an evaluator agrees with people.

A calibration dataset holds recorded outputs with a human label (pass,
partial, fail or a 0-1 score). Running an evaluator over the rows that name
it gives accuracy, precision and recall for "pass", and Cohen's kappa. The
figures are stored on the evaluator with the date and its version; editing
the evaluator clears them. Up to three labelled rows can also be given to an
LLM evaluator as few-shot examples.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from . import datasets, judge
from .rules import RULE_TYPES
from .verdict import FAIL, PARTIAL, PASS, from_score

MAX_ROWS = 200


def _text(value) -> str:
    """Verdict reasons are a string; older or hand-made ones may be a list."""
    if isinstance(value, (list, tuple)):
        return "; ".join(str(x) for x in value)
    return str(value or "")


class CalibrationError(ValueError):
    pass


def _norm(text: Any) -> str:
    return str(text or "").strip().lower()


def matches(row: Dict[str, Any], ev: Dict[str, Any]) -> bool:
    """A calibration row names its evaluator by id, built-in key or name."""
    want = _norm(row.get("evaluator"))
    if not want:
        return False
    return want in {_norm(ev.get("id")), _norm(ev.get("builtin_key")), _norm(ev.get("name"))}


def label_status(label: Any) -> Optional[str]:
    text = _norm(label)
    if text in (PASS, PARTIAL, FAIL):
        return text
    score = datasets.label_score(label)
    if score is None:
        return None
    return PASS if score >= 0.8 else PARTIAL if score >= 0.4 else FAIL


def _specs(ev: Dict[str, Any]) -> List[Dict[str, Any]]:
    if ev["family"] == "rule":
        return RULE_TYPES[ev["type"]]["inputs"]
    return judge.TEMPLATES[ev["type"]]["inputs"]


def inputs_for(ev: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    """Maps a calibration row onto the evaluator's inputs: the question, the
    recorded output for the first thing being judged, the expected value for
    ground-truth inputs and the recorded input for any other context."""
    out, judged = {}, False
    expected = row.get("expected")
    for spec in _specs(ev):
        name = spec["name"]
        if name in ("question", "original"):
            out[name] = row.get("question")
        elif spec.get("expected"):
            out[name] = expected if expected not in (None, "") else None
        elif not judged:
            out[name] = row.get("output")
            judged = True
        else:
            out[name] = row.get("input")
    return out


def evaluate_row(ev: Dict[str, Any], row: Dict[str, Any], *, judge_model: Optional[str], company_code, user_id,
                 examples=None):
    values = inputs_for(ev, row)
    pt = float(ev.get("pass_threshold") if ev.get("pass_threshold") is not None else 1.0)
    part = ev.get("partial_threshold")
    part = float(part) if part not in (None, "") else None
    params = dict(ev.get("params") or {})
    if ev["family"] == "rule":
        out = RULE_TYPES[ev["type"]]["fn"](values, params)
        if hasattr(out, "status"):
            return out
        score, reasons, issues = out
        return from_score(score, pt, part, reasons, issues)
    model = params.get("judge_model") or judge_model
    if not model:
        raise CalibrationError("Choose a judge model.")
    return judge.run_judge(ev["type"], values, params, model_name=model, company_code=company_code, user_id=user_id,
                           pass_threshold=pt, partial_threshold=part, votes=int(params.get("votes") or 1),
                           examples=examples, use_cache=True)


def kappa(pairs: List[tuple]) -> Optional[float]:
    """Cohen's kappa over (human, evaluator) category pairs."""
    n = len(pairs)
    if n == 0:
        return None
    cats = sorted({c for p in pairs for c in p})
    observed = sum(1 for h, e in pairs if h == e) / n
    expected = sum((sum(1 for h, _ in pairs if h == c) / n) * (sum(1 for _, e in pairs if e == c) / n) for c in cats)
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else 0.0
    return round((observed - expected) / (1 - expected), 4)


def metrics(pairs: List[tuple]) -> Dict[str, Any]:
    n = len(pairs)
    if not n:
        return {"rows": 0, "accuracy": None, "precision": None, "recall": None, "kappa": None}
    tp = sum(1 for h, e in pairs if h == PASS and e == PASS)
    fp = sum(1 for h, e in pairs if h != PASS and e == PASS)
    fn = sum(1 for h, e in pairs if h == PASS and e != PASS)
    confusion: Dict[str, Dict[str, int]] = {}
    for h, e in pairs:
        confusion.setdefault(h, {}).setdefault(e, 0)
        confusion[h][e] += 1
    return {"rows": n, "accuracy": round(sum(1 for h, e in pairs if h == e) / n, 4),
            "precision": round(tp / (tp + fp), 4) if tp + fp else None,
            "recall": round(tp / (tp + fn), 4) if tp + fn else None,
            "kappa": kappa(pairs), "confusion": confusion}


def calibrate(scope, evaluator_row, dataset, *, version: Optional[int] = None, judge_model: Optional[str] = None,
              save: bool = True) -> Dict[str, Any]:
    from app import db

    from .registry import as_config

    if dataset.kind != "calibration":
        raise CalibrationError("Choose a calibration dataset.")
    v = datasets.get_version(dataset.id, version)
    if v is None:
        raise CalibrationError("The dataset has no saved rows.")
    ev = as_config(evaluator_row)
    rows = [r for r in (v.rows or []) if r.get("active", True) and matches(r, ev) and label_status(r.get("label"))]
    if not rows:
        raise CalibrationError(f"No labelled rows in {dataset.name} name this evaluator "
                               f"(use its name, built-in key or id {ev['id']} in the evaluator column).")
    rows = rows[:MAX_ROWS]
    pairs, details, errors = [], [], 0
    for r in rows:
        human = label_status(r.get("label"))
        try:
            verdict = evaluate_row(ev, r, judge_model=judge_model, company_code=scope.company_code,
                                   user_id=scope.user.id)
        except CalibrationError:
            raise
        except Exception as e:
            errors += 1
            details.append({"id": r.get("id"), "human": human, "evaluator": "error", "reason": str(e)[:200]})
            continue
        got = verdict.status if verdict.status in (PASS, PARTIAL, FAIL) else None
        if got is None:
            errors += 1
            details.append({"id": r.get("id"), "human": human, "evaluator": verdict.status,
                            "reason": _text(verdict.reasons)[:200]})
            continue
        pairs.append((human, got))
        details.append({"id": r.get("id"), "human": human, "evaluator": got, "score": verdict.score,
                        "agree": human == got, "reason": _text(verdict.reasons)[:200]})
    result = {**metrics(pairs), "errors": errors, "dataset_id": dataset.id, "dataset_version": v.version,
              "evaluator_version": ev["version"], "judge_model": (ev.get("params") or {}).get("judge_model") or judge_model,
              "measured_at": datetime.utcnow().isoformat(timespec="seconds"),
              "disagreements": [d for d in details if not d.get("agree")][:50]}
    if save and pairs:
        evaluator_row.calibration = {k: v for k, v in result.items() if k != "disagreements"}
        db.session.commit()
    return result


def examples_for(scope_key: str, ev: Dict[str, Any], limit: int = 3) -> List[Dict[str, Any]]:
    """Labelled rows naming the evaluator, from the company's calibration
    datasets: one per label where possible, so the judge sees the range."""
    from app.models.evaluation import EvalDataset
    picked: Dict[str, Dict[str, Any]] = {}
    extra: List[Dict[str, Any]] = []
    for ds in EvalDataset.query.filter_by(scope_key=scope_key, kind="calibration", archived=False).all():
        v = datasets.get_version(ds.id)
        for r in (v.rows if v else []) or []:
            status = label_status(r.get("label"))
            if not (r.get("active", True) and status and matches(r, ev)):
                continue
            ex = {"input": r.get("input") or r.get("question"), "output": r.get("output"), "label": status,
                  "note": r.get("note")}
            if status not in picked:
                picked[status] = ex
            else:
                extra.append(ex)
    out = list(picked.values()) + extra
    return out[:limit]
