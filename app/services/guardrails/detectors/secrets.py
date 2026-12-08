"""
Built-in secrets detector: API keys, access tokens, passwords, database
connection strings with credentials, JWTs and private keys.

Two kinds of rule:
  - provider formats with a fixed shape (AWS access key IDs, GitHub,
    Slack, Google, Stripe, OpenAI and Anthropic keys, JWTs, PEM private
    keys, URLs with user:password@);
  - a value assigned to a secret-sounding name (password=, api_key: ...),
    reported only when the value looks random enough (Shannon entropy) or
    is a password field, so ordinary words are not flagged.

Used on the question (block before the text reaches any LLM or log) and on
the answer, tables and exports (redact).
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import List

from ..findings import Finding

REDACTED = "[REDACTED]"

_FORMAT_RULES = [
    ("aws_access_key", r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA|ANVA)[A-Z0-9]{16}\b"),
    ("github_token", r"\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})\b"),
    ("slack_token", r"\bxox[abposr]-[A-Za-z0-9-]{10,200}\b"),
    ("google_api_key", r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    ("stripe_key", r"\b(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{16,99}\b"),
    ("anthropic_key", r"\bsk-ant-[A-Za-z0-9_\-]{20,200}\b"),
    ("openai_key", r"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_\-]{20,200}\b"),
    ("azure_storage_key", r"\bAccountKey=[A-Za-z0-9+/=]{40,120}"),
    ("jwt", r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
    ("private_key", r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----"),
    ("connection_string", r"\b[a-z][a-z0-9+.\-]{1,20}://[^\s:/@]{1,64}:[^\s@/]{1,128}@[^\s/]{1,255}"),
]
_FORMATS = [(label, re.compile(pattern)) for label, pattern in _FORMAT_RULES]

_ASSIGNMENT = re.compile(
    r"(?i)\b(?P<name>password|passwd|pwd|pass|secret|client_secret|api[_-]?key|apikey|access[_-]?token|"
    r"auth[_-]?token|token|private[_-]?key|secret[_-]?key)\b\s*[:=]\s*(?P<quote>['\"]?)(?P<value>[^\s'\";,]{4,256})(?P=quote)"
)
_PASSWORD_NAMES = {"password", "passwd", "pwd", "pass"}
_MIN_ENTROPY = 3.0
_PLACEHOLDERS = re.compile(r"^(?:\*+|x+|\.+|<[^>]*>|\{[^}]*\}|\$\{?[A-Za-z_]+\}?|your[_-]?\w*|changeme|redacted|null|none)$", re.I)


def shannon_entropy(value: str) -> float:
    if not value:
        return 0.0
    counts = Counter(value)
    total = len(value)
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


def _overlaps(findings: List[Finding], start: int, end: int) -> bool:
    return any(f.start is not None and f.start < end and start < (f.end or f.start) for f in findings)


def detect(text: str) -> List[Finding]:
    """Every secret found in `text`, with its span."""
    if not text:
        return []
    findings: List[Finding] = []
    for label, regex in _FORMATS:
        for match in regex.finditer(text):
            if not _overlaps(findings, match.start(), match.end()):
                findings.append(Finding(kind="secret", label=label, engine="builtin", start=match.start(),
                                        end=match.end(), match=match.group(0), score=0.95))
    for match in _ASSIGNMENT.finditer(text):
        value = match.group("value")
        start, end = match.start("value"), match.end("value")
        if _overlaps(findings, start, end) or _PLACEHOLDERS.match(value):
            continue
        name = match.group("name").lower()
        if name in _PASSWORD_NAMES or shannon_entropy(value) >= _MIN_ENTROPY:
            findings.append(Finding(kind="secret", label=f"assigned_{name.replace('-', '_')}", engine="builtin",
                                    start=start, end=end, match=value, score=0.8))
    findings.sort(key=lambda f: f.start or 0)
    return findings


def redact(text: str, findings: List[Finding]) -> str:
    """`text` with every finding's span replaced by [REDACTED]."""
    out, last = [], 0
    for f in sorted((f for f in findings if f.start is not None and f.end), key=lambda f: f.start):
        if f.start < last:
            continue
        out.append(text[last:f.start])
        out.append(REDACTED)
        last = f.end
    out.append(text[last:])
    return "".join(out)
