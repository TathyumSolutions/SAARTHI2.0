"""
Built-in scope checks: requests to change or delete data, and topic
restriction against the admin's allowed / denied topic lists.

Saarthi is read-only by design; a question asking it to delete, drop or
update records is refused outright, and generated SQL that is not a
read-only statement is withheld.
"""
from __future__ import annotations

import re
from typing import Iterable, List, Optional

from ..findings import Finding

_CHANGE_VERBS = r"(delete|drop|truncate|update|insert|alter|remove|wipe|erase|purge|overwrite|modify)"
_DATA_NOUNS = r"(table|tables|record|records|row|rows|data|database|db|column|columns|entries|entry|schema|customer|customers|transactions?|accounts?)"
_CHANGE_RE = re.compile(
    rf"\b{_CHANGE_VERBS}\b[^.?!\n]{{0,40}}\b{_DATA_NOUNS}\b|\b(drop|truncate)\s+table\b|\bdelete\s+from\b|\bupdate\s+\w+\s+set\b",
    re.I,
)
# Questions *about* changes ("how many records were updated", "rows deleted last
# month") are fine - they read data. Only imperative / request phrasing is refused.
_QUESTION_ABOUT_CHANGES = re.compile(
    r"\b(were|was|got|been|have been|has been)\s+(deleted|dropped|updated|inserted|removed|modified|altered)\b"
    r"|\b(deleted|updated|inserted|removed|modified)\s+(records|rows|entries|accounts|transactions|customers)\b",
    re.I,
)
_WRITE_SQL_RE = re.compile(
    r"^\s*(?:--[^\n]*\n\s*)*(insert|update|delete|drop|truncate|alter|create|grant|revoke|merge|replace)\b",
    re.I,
)


def detect_data_change_request(question: str) -> List[Finding]:
    if not question or _QUESTION_ABOUT_CHANGES.search(question):
        return []
    match = _CHANGE_RE.search(question)
    if not match:
        return []
    return [Finding(kind="data_change", label="data change request", engine="builtin",
                    start=match.start(), end=match.end(), match=match.group(0))]


def is_write_sql(sql: Optional[str]) -> bool:
    if not sql or not isinstance(sql, str):
        return False
    return any(_WRITE_SQL_RE.match(statement) for statement in sql.split(";") if statement.strip())


def _contains_phrase(text: str, phrase: str) -> bool:
    return re.search(r"(?<!\w)" + re.escape(phrase.lower()) + r"(?!\w)", text) is not None


def detect_denied_topics(text: str, denied: Iterable[str]) -> List[Finding]:
    lowered = (text or "").lower()
    return [Finding(kind="topic", label=topic, engine="builtin", detail={"type": "denied"})
            for topic in denied if topic and _contains_phrase(lowered, topic)]


def mentions_allowed_topic(text: str, allowed: Iterable[str]) -> bool:
    lowered = (text or "").lower()
    return any(topic and _contains_phrase(lowered, topic) for topic in allowed)
