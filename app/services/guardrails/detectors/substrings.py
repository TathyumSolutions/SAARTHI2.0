"""
Banned substrings: an admin's list of words and phrases that must never
appear in a question (SQL keywords, code names, known jailbreak phrases)
or in an answer (internal table names, system-prompt fragments).

Matching is either anywhere in the text ("substring") or on whole words
only ("word"), case-insensitive unless asked otherwise. It is the
cheapest check, so it runs before any model is called.
"""
from __future__ import annotations

import re
from typing import Iterable, List

from ..findings import Finding

MATCH_MODES = ("substring", "word")


def _pattern(item: str, mode: str, case_sensitive: bool) -> re.Pattern:
    body = re.escape(item)
    if mode == "word":
        body = r"(?<!\w)" + body + r"(?!\w)"
    return re.compile(body, 0 if case_sensitive else re.I)


def detect(text: str, items: Iterable[str], *, mode: str = "substring", case_sensitive: bool = False) -> List[Finding]:
    if not text:
        return []
    findings: List[Finding] = []
    for item in items or []:
        item = str(item or "").strip()
        if not item:
            continue
        for match in _pattern(item, mode, case_sensitive).finditer(text):
            findings.append(Finding(kind="substring", label=item, engine="builtin",
                                    start=match.start(), end=match.end(), match=match.group(0)))
    findings.sort(key=lambda f: f.start or 0)
    return findings
