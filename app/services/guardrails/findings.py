"""
Engine-neutral result types. Every engine - built-in or cloud - reports
what it found as Finding objects, so masking, blocking, the Verified
badge and the violations log work the same whichever engine ran.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from .policy import ACTION_ORDER


@dataclass
class Finding:
    kind: str                       # pii | profanity | toxicity | injection | topic | grounding | ...
    label: str                      # e.g. "aadhaar", "hate", "Investment advice"
    engine: str = "builtin"
    score: Optional[float] = None   # 0..1 when the engine gives one
    start: Optional[int] = None     # span in the checked text (for masking)
    end: Optional[int] = None
    match: Optional[str] = None
    detail: Dict[str, Any] = field(default_factory=dict)

    def public(self) -> Dict[str, Any]:
        """Serialisable form without the raw matched text."""
        data = asdict(self)
        data.pop("match", None)
        return data


@dataclass
class CheckResult:
    check: str                      # policy check name, e.g. "pii", "numeric_check"
    stage: str                      # input | output
    action: str = "allow"           # allow | warn | mask | regenerate | block
    findings: List[Finding] = field(default_factory=list)
    message: str = ""               # user-facing note / block message
    engine: str = "builtin"
    error: Optional[str] = None     # engine failure, if any

    @property
    def flagged(self) -> bool:
        return self.action != "allow"

    def summary(self) -> Dict[str, Any]:
        return {
            "check": self.check,
            "stage": self.stage,
            "action": self.action,
            "engine": self.engine,
            "message": self.message,
            "error": self.error,
            "findings": [f.public() for f in self.findings][:20],
        }


def strongest(actions: List[str]) -> str:
    """The most severe action in the list (block > regenerate > mask > warn > allow)."""
    best = "allow"
    for action in actions:
        if action in ACTION_ORDER and ACTION_ORDER.index(action) > ACTION_ORDER.index(best):
            best = action
    return best
