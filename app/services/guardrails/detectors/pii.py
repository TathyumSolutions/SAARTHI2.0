"""
Built-in PII detector: Indian identifiers and common contact details,
using strict patterns plus checksums (Verhoeff for Aadhaar, Luhn for
cards, mod-36 for GSTIN) so ordinary numbers in business data are not
mistaken for IDs. Types that are too ambiguous on their own (passport,
voter ID, date of birth, bare account numbers) are only reported when a
keyword such as "passport" or "a/c" sits right before the value.

Person names and postal addresses need a language model and are left to
the cloud engines (Azure Language, GCP SDP, AWS Bedrock).
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Optional

from ..findings import Finding

# ---------------------------------------------------------------------------
# Checksums
# ---------------------------------------------------------------------------

_VERHOEFF_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_VERHOEFF_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_valid(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if not digits:
        return False
    check = 0
    for i, digit in enumerate(reversed(digits)):
        check = _VERHOEFF_D[check][_VERHOEFF_P[i % 8][digit]]
    return check == 0


def luhn_valid(number: str) -> bool:
    digits = [int(c) for c in number if c.isdigit()]
    if len(digits) < 13:
        return False
    total = 0
    for i, digit in enumerate(reversed(digits)):
        if i % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(gstin: str) -> bool:
    gstin = gstin.upper()
    if len(gstin) != 15 or any(c not in _GSTIN_CHARS for c in gstin):
        return False
    total = 0
    for i, char in enumerate(gstin[:14]):
        product = _GSTIN_CHARS.index(char) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36] == gstin[14]


# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

_KEYWORD_WINDOW = 40

_PATTERNS = [
    # (type, compiled regex, validator or None, keyword regex required before it or None)
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}\b"), None, None),
    ("card", re.compile(r"(?<![\d-])[3-6]\d{3}(?:[ -]?\d{4}){2}[ -]?\d{1,7}(?![\d-])"), luhn_valid, None),
    ("aadhaar", re.compile(r"(?<![\d-])[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}(?![\d-])"), verhoeff_valid, None),
    ("gstin", re.compile(r"\b\d{2}[A-Za-z]{5}\d{4}[A-Za-z][1-9A-Za-z][Zz][0-9A-Za-z]\b"), gstin_valid, None),
    ("pan", re.compile(r"\b[A-Za-z]{3}[PCHFATBLJGpchfatbljg][A-Za-z]\d{4}[A-Za-z]\b"), None, None),
    ("driving_licence", re.compile(r"\b[A-Za-z]{2}[- ]?\d{2}[- ]?(?:19|20)\d{2}[- ]?\d{7}\b"), None, None),
    ("bank_account", re.compile(r"\b[A-Za-z]{4}0[A-Za-z0-9]{6}\b"), None,
     re.compile(r"ifsc", re.I)),
    ("bank_account", re.compile(r"(?<!\d)\d{9,18}(?!\d)"), None,
     re.compile(r"\b(?:a/?c|acct|account|bank)\b", re.I)),
    ("upi", re.compile(r"\b[A-Za-z0-9._\-]{2,64}@[A-Za-z]{2,32}\b(?!\.)"), None, None),
    ("phone", re.compile(r"(?<![\d+])(?:\+?91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}(?!\d)"), None, None),
    ("phone", re.compile(r"(?<![\w+])\+(?:[1-9]\d{0,2})[ -]?\d{2,4}[ -]?\d{3,4}[ -]?\d{3,4}(?!\d)"), None, None),
    ("passport", re.compile(r"\b[A-PR-WYa-pr-wy][1-9]\d ?\d{4}[1-9]\b"), None,
     re.compile(r"passport", re.I)),
    ("voter_id", re.compile(r"\b[A-Za-z]{3}\d{7}\b"), None,
     re.compile(r"\b(?:voter|epic|election)\b", re.I)),
    ("dob", re.compile(
        r"\b(?:\d{1,2}[/.\-]\d{1,2}[/.\-](?:19|20)\d{2}|(?:19|20)\d{2}-\d{1,2}-\d{1,2}"
        r"|\d{1,2}[ \-](?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*[ \-,]+(?:19|20)\d{2})\b", re.I), None,
     re.compile(r"\b(?:dob|d\.o\.b|date of birth|birth ?date|born)\b", re.I)),
]


def _overlaps(start: int, end: int, taken: List[range]) -> bool:
    return any(start < r.stop and end > r.start for r in taken)


def detect(text: str, enabled_types: Optional[Iterable[str]] = None,
           custom_patterns: Optional[List[Dict[str, str]]] = None,
           allow_list: Optional[Iterable[str]] = None) -> List[Finding]:
    """PII findings in `text`, non-overlapping, in text order.

    enabled_types limits which built-in types are reported (None = all);
    custom_patterns are admin-defined {"name", "pattern"} entries reported
    with label "custom:<name>"; allow_list values are never reported.
    """
    if not text:
        return []
    enabled = set(enabled_types) if enabled_types is not None else None
    allowed = {a.strip().lower() for a in (allow_list or []) if a and a.strip()}
    findings: List[Finding] = []
    taken: List[range] = []

    def add(label: str, match: re.Match) -> None:
        value = match.group(0)
        if value.strip().lower() in allowed:
            return
        if _overlaps(match.start(), match.end(), taken):
            return
        taken.append(range(match.start(), match.end()))
        findings.append(Finding(kind="pii", label=label, engine="builtin",
                                start=match.start(), end=match.end(), match=value, score=1.0))

    for pattern in custom_patterns or []:
        try:
            regex = re.compile(pattern["pattern"])
        except (re.error, KeyError, TypeError):
            continue
        for match in regex.finditer(text):
            if match.group(0):
                add(f"custom:{pattern['name']}", match)

    for label, regex, validator, keyword in _PATTERNS:
        if enabled is not None and label not in enabled:
            continue
        for match in regex.finditer(text):
            if validator and not validator(match.group(0)):
                continue
            if keyword and not keyword.search(text[max(0, match.start() - _KEYWORD_WINDOW):match.start()]):
                continue
            if label == "pan" and not match.group(0).isupper():
                continue
            add(label, match)

    findings.sort(key=lambda f: f.start or 0)
    return findings


# ---------------------------------------------------------------------------
# Column names that hold PII (for masking whole result-table columns)
# ---------------------------------------------------------------------------

_COLUMN_RULES = [
    ("aadhaar", re.compile(r"aadh?aar|\buid\b")),
    ("pan", re.compile(r"(^|_)pan(_|$)|pan_?(no|num|number|card)")),
    ("email", re.compile(r"e_?mail|mail_?id")),
    ("phone", re.compile(r"phone|mobile|(^|_)cell(_|$)|contact_?(no|num|number)|whatsapp")),
    ("card", re.compile(r"card_?(no|num|number)|credit_?card|debit_?card|(^|_)cc_?(no|num|number)")),
    ("bank_account", re.compile(r"account_?(no|num|number)|acct_?(no|num|number)|bank_?account|(^|_)a_?c_?no|ifsc")),
    ("upi", re.compile(r"(^|_)upi|(^|_)vpa(_|$)")),
    ("gstin", re.compile(r"gstin|gst_?(no|num|number)")),
    ("passport", re.compile(r"passport")),
    ("voter_id", re.compile(r"voter|(^|_)epic(_|$)")),
    ("driving_licence", re.compile(r"driving_?licen[cs]e|(^|_)dl_?(no|num|number)")),
    ("dob", re.compile(r"(^|_)dob(_|$)|date_?of_?birth|birth_?date")),
    ("person_name", re.compile(r"(customer|borrower|applicant|employee|person|full|first|last|guarantor)_?name")),
    ("address", re.compile(r"address|(^|_)addr(_|$)")),
]


def column_pii_type(column: str) -> Optional[str]:
    """The PII type a result column holds, judged from its name."""
    name = re.sub(r"[^a-z0-9]+", "_", str(column or "").lower()).strip("_")
    for label, rule in _COLUMN_RULES:
        if rule.search(name):
            return label
    return None


# Columns that hold a person's details under names the rules above leave out.
# Only used for what a cloud model is sent: the real value is put back into
# its reply, so matching a column too many changes nothing the user sees.
_PERSON_ROLES = ("customer|employee|agent|borrower|client|patient|student|member|user|payee|person|owner|manager|"
                 "operator|inspector|applicant|contact|candidate|staff|salesperson|guarantor|nominee|father|mother|"
                 "spouse|doctor|teacher|holder|beneficiary|supervisor|officer|tenant|driver")
_EGRESS_NAME = re.compile(rf"(^|_)(first|last|middle|full|sur|given|family)_?name(_|$)|(^|_)({_PERSON_ROLES})_(full_)?name(_|$)"
                          rf"|^contact_person$|^name\d?$|^({_PERSON_ROLES})$")
_NOT_PERSONAL = re.compile(r"^(ip|mac|web|count|total|num|has|is|avg|sum)_|_(count|total|type|status|verified|flag|pct|percent|id)$")


def egress_column_type(column: str) -> Optional[str]:
    """Like column_pii_type(), for data on its way to a cloud model."""
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(column or ""))
    name = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")
    if not name or _NOT_PERSONAL.search(name):
        return None
    return column_pii_type(name) or ("person_name" if _EGRESS_NAME.search(name) else None)
