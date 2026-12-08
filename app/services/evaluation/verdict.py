"""The one result shape every evaluator returns, whichever family.

    {"status": pass | partial | fail | error | skipped | na,
     "score": 0..1 or None, "reasons": str, "issues": [str, ...]}

skipped: a required input is missing (e.g. no expected value in the
dataset row) - never counted as a fail. na: the evaluator does not apply to
this route or stage, or the stage did not run.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

PASS, PARTIAL, FAIL, ERROR, SKIPPED, NA = "pass", "partial", "fail", "error", "skipped", "na"
SCORED = (PASS, PARTIAL, FAIL)


@dataclass
class Verdict:
    status: str
    score: Optional[float] = None
    reasons: str = ""
    issues: List[str] = field(default_factory=list)
    details: Dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> Dict[str, Any]:
        return asdict(self)


def skipped(reason: str) -> Verdict:
    return Verdict(SKIPPED, None, reason)


def na(reason: str) -> Verdict:
    return Verdict(NA, None, reason)


def error(reason: str) -> Verdict:
    return Verdict(ERROR, None, reason)


def from_score(score: float, pass_threshold: float, partial_threshold: Optional[float], reasons: str = "",
               issues: Optional[List[str]] = None, details: Optional[Dict[str, Any]] = None) -> Verdict:
    """Status from a 0..1 score: at or above the pass threshold passes; at or
    above the partial threshold (if set) is partial; otherwise fail."""
    score = max(0.0, min(1.0, float(score)))
    if score >= pass_threshold - 1e-9:
        status = PASS
    elif partial_threshold is not None and score >= partial_threshold - 1e-9:
        status = PARTIAL
    elif partial_threshold is None and 0 < score < pass_threshold and pass_threshold >= 1.0:
        status = PARTIAL   # all-or-nothing checks (threshold 1) that got part of the way
    else:
        status = FAIL
    return Verdict(status, round(score, 4), reasons, list(issues or []), dict(details or {}))
