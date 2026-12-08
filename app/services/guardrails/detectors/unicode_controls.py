"""
Bidirectional-control and invisible characters.

Unicode bidi controls (U+202A-U+202E, U+2066-U+2069, U+200E/F, U+061C)
reorder how text is displayed, and zero-width and tag characters are not
displayed at all. Both make a question read one way to a person and
another way to a language model - a known way to smuggle instructions in
through copied emails and imported documents ("Trojan Source"). They are
stripped (or the question blocked) before the pipeline runs.
"""
from __future__ import annotations

from typing import Dict, List

from ..findings import Finding

BIDI = {
    "‪": "LRE", "‫": "RLE", "‬": "PDF", "‭": "LRO", "‮": "RLO",
    "⁦": "LRI", "⁧": "RLI", "⁨": "FSI", "⁩": "PDI",
    "‎": "LRM", "‏": "RLM", "؜": "ALM",
}
INVISIBLE = {
    "​": "ZWSP", "‌": "ZWNJ", "‍": "ZWJ", "⁠": "WJ", "﻿": "BOM",
    "­": "SHY", "᠎": "MVS", "⁡": "FA", "⁢": "IT", "⁣": "IS", "⁤": "IP",
}


def _name(ch: str) -> str:
    if ch in BIDI:
        return BIDI[ch]
    if ch in INVISIBLE:
        return INVISIBLE[ch]
    if 0xE0000 <= ord(ch) <= 0xE007F:
        return "TAG"
    return ""


def detect(text: str) -> List[Finding]:
    """One finding per run of control characters."""
    if not text:
        return []
    findings: List[Finding] = []
    i = 0
    while i < len(text):
        name = _name(text[i])
        if not name:
            i += 1
            continue
        start = i
        names: Dict[str, int] = {}
        while i < len(text) and _name(text[i]):
            n = _name(text[i])
            names[n] = names.get(n, 0) + 1
            i += 1
        label = "bidi" if any(n in BIDI.values() for n in names) else "invisible"
        findings.append(Finding(kind="unicode_control", label=label, engine="builtin", start=start, end=i,
                                match=text[start:i],
                                detail={"characters": [f"{n} x{c}" for n, c in names.items()],
                                        "codepoints": sorted({f"U+{ord(ch):04X}" for ch in text[start:i]})}))
    return findings


def strip(text: str) -> str:
    return "".join(ch for ch in (text or "") if not _name(ch))
