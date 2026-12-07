"""
Masking helpers: turn PII findings into masked text, and mask result
tables cell by cell (or whole columns whose names say they hold PII).
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Iterable, List, Optional

from .findings import Finding

_DIGIT_TYPES = {"aadhaar", "phone", "card", "bank_account", "passport", "voter_id",
                "driving_licence", "pan", "gstin"}


def mask_value(label: str, value: str) -> str:
    """A readable masked form: ID-like values keep their last 4 characters
    (XXXX-XXXX-1234), emails and UPI IDs keep their first letter and
    domain/handle, everything else becomes [REDACTED:<TYPE>]."""
    value = str(value)
    if label in ("email", "upi") and "@" in value:
        local, _, domain = value.partition("@")
        return f"{local[:1]}***@{domain}"
    if label in _DIGIT_TYPES:
        alnum_positions = [i for i, c in enumerate(value) if c.isalnum()]
        keep = set(alnum_positions[-4:])
        return "".join(
            c if (i in keep or not c.isalnum()) else "X" for i, c in enumerate(value)
        )
    tag = label.split(":", 1)[-1].upper().replace(" ", "_")
    return f"[REDACTED:{tag}]"


def apply_spans(text: str, findings: Iterable[Finding],
                replacer: Callable[[Finding], str]) -> str:
    """Replaces each finding's span in `text` with replacer(finding)."""
    spans = sorted(
        (f for f in findings if f.start is not None and f.end is not None and f.end > f.start),
        key=lambda f: f.start,
    )
    out, cursor = [], 0
    for finding in spans:
        if finding.start < cursor:
            continue
        out.append(text[cursor:finding.start])
        out.append(replacer(finding))
        cursor = finding.end
    out.append(text[cursor:])
    return "".join(out)


def mask_text(text: str, findings: Iterable[Finding]) -> str:
    return apply_spans(text, findings, lambda f: mask_value(f.label, f.match or text[f.start:f.end]))


def mask_table(rows: List[Dict[str, Any]], detect: Callable[[str], List[Finding]],
               column_type: Optional[Callable[[str], Optional[str]]] = None) -> tuple:
    """Masks a list-of-dicts result table. Returns (rows, masked_cells,
    masked_columns). `detect` finds PII in one cell's text; `column_type`
    (optional) names the PII type of a whole column from its header, in
    which case every value in it is masked."""
    if not isinstance(rows, list):
        return rows, 0, []
    columns = []
    for row in rows[:1]:
        if isinstance(row, dict):
            columns = list(row.keys())
    whole_columns = {}
    if column_type:
        for column in columns:
            label = column_type(column)
            if label:
                whole_columns[column] = label

    masked_cells = 0
    out = []
    for row in rows:
        if not isinstance(row, dict):
            out.append(row)
            continue
        new_row = {}
        for column, value in row.items():
            if value is None or isinstance(value, bool):
                new_row[column] = value
                continue
            if column in whole_columns:
                new_row[column] = mask_value(whole_columns[column], value)
                masked_cells += 1
                continue
            if isinstance(value, float):
                new_row[column] = value
                continue
            text = str(value)
            if isinstance(value, int) and len(text.lstrip("-")) < 9:
                new_row[column] = value
                continue
            found = detect(text)
            if found:
                new_row[column] = mask_text(text, found)
                masked_cells += 1
            else:
                new_row[column] = value
        out.append(new_row)
    return out, masked_cells, sorted(whole_columns)


# ---------------------------------------------------------------------------
# Profanity masking
# ---------------------------------------------------------------------------

def star_word(word: str) -> str:
    if len(word) <= 1:
        return "*"
    return word[0] + "*" * (len(word) - 1)


_WS = re.compile(r"\s+")


def excerpt(text: str, limit: int = 300) -> str:
    text = _WS.sub(" ", str(text or "")).strip()
    return text if len(text) <= limit else text[:limit] + "…"
