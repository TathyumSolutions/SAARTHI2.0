"""
Built-in profanity filter for English, Hindi (Devanagari) and Hinglish
(romanised Hindi), plus the admin's own blocked words.

Matching is per whole word, after normalising common disguises (leet
characters such as 1/3/@/$, stars, repeated letters - "f*ck", "sh1t",
"fuuuck"), so innocent words that merely contain a bad word ("Scunthorpe",
"assessment", "class") are not flagged. A few strong roots also match as
word prefixes ("fucking", "bitches"). Words on the admin's allowed-terms
list are never flagged.
"""
from __future__ import annotations

import re
from typing import Dict, Iterable, List, Set

from ..findings import Finding

_EN = {
    "fuck", "fucker", "fucking", "fucked", "motherfucker", "shit", "shitty", "bullshit",
    "bitch", "bastard", "asshole", "arsehole", "dick", "dickhead", "cunt", "prick",
    "pussy", "slut", "whore", "wanker", "twat", "bollocks", "douche", "douchebag",
    "jackass", "dumbass", "piss", "cock", "cocksucker",
    # slurs
    "nigger", "nigga", "faggot", "fag", "retard", "chink", "spic", "kike", "tranny",
}
_HINGLISH = {
    "chutiya", "chutiye", "chutia", "madarchod", "maderchod", "bhenchod", "behenchod",
    "bhencho", "bhosdike", "bhosdi", "bhosda", "gaand", "gandu", "lund", "lauda", "laude",
    "lavda", "randi", "harami", "haramzada", "haramkhor", "kamina", "kamine", "jhaant",
    "chod", "chodu", "tharki",
}
_HI = {
    "चूतिया", "चुतिया", "मादरचोद", "भेनचोद", "बहनचोद", "भोसड़ीके", "भोसडीके", "गांडू",
    "गान्डू", "लंड", "लौड़ा", "रंडी", "हरामी", "हरामज़ादा", "हरामजादा", "कमीना", "कमीने",
}
_STRONG_PREFIXES = {
    "en": ("fuck", "motherfuck", "bitch", "cunt"),
    "hinglish": ("chutiy", "madarchod", "bhenchod", "behenchod", "bhosd", "haramzad"),
}

_LEET = str.maketrans({"@": "a", "4": "a", "$": "s", "5": "s", "0": "o", "1": "i",
                       "!": "i", "3": "e", "7": "t", "+": "t", "|": "i"})
# \u0900-\u097F keeps Devanagari vowel signs (matras) inside a word.
_TOKEN_RE = re.compile(r"[\w\u0900-\u097F@$!*+|]+", re.UNICODE)


def _collapse(word: str) -> str:
    return re.sub(r"(.)\1+", r"\1", word)


def _normalise(token: str) -> str:
    # Trailing "!" / "|" are punctuation ("fuuuck!"), inner ones are leet ("sh!t").
    token = token.rstrip("!|").lower().translate(_LEET)
    return re.sub(r"[^\w\u0900-\u097F]", "", token)


def _variants(words: Iterable[str]) -> Set[str]:
    out = set()
    for word in words:
        word = word.lower()
        out.add(word)
        out.add(_collapse(word))
    return out


def word_list(languages: Dict[str, bool]) -> Set[str]:
    words: Set[str] = set()
    if languages.get("en", True):
        words |= _EN
    if languages.get("hinglish"):
        words |= _HINGLISH
    if languages.get("hi"):
        words |= _HI
    return words


def _star_match(token: str, words: Set[str]) -> bool:
    """'f*ck', 'sh**' - a starred token matching a listed word letter for letter."""
    if "*" not in token or len(token) < 3:
        return False
    pattern = re.compile("^" + re.escape(token.lower()).replace(r"\*", "[a-z]") + "$")
    return any(len(w) == len(token) and pattern.match(w) for w in words if w.isascii())


def detect(text: str, languages: Dict[str, bool], custom_blocked: Iterable[str] = (),
           allowed_terms: Iterable[str] = ()) -> List[Finding]:
    if not text:
        return []
    base = word_list(languages)
    prefixes = tuple(p for lang, roots in _STRONG_PREFIXES.items() if languages.get(lang, lang == "en") for p in roots)
    words = _variants(base)
    allowed = {a.lower() for a in allowed_terms}
    phrases = [c.lower() for c in custom_blocked if " " in c.strip()]
    words |= _variants(c for c in custom_blocked if " " not in c.strip())

    findings: List[Finding] = []
    for match in _TOKEN_RE.finditer(text):
        raw = match.group(0)
        if raw.lower() in allowed:
            continue
        norm = _normalise(raw)
        if not norm or norm in allowed:
            continue
        hit = (
            norm in words or _collapse(norm) in words
            or (prefixes and (norm.startswith(prefixes) or _collapse(norm).startswith(prefixes)))
            or _star_match(raw, base)
        )
        if hit:
            word = raw.rstrip("!|") or raw
            findings.append(Finding(kind="profanity", label="profanity", engine="builtin",
                                    start=match.start(), end=match.start() + len(word), match=word, score=1.0))

    lowered = text.lower()
    for phrase in phrases:
        for match in re.finditer(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", lowered):
            findings.append(Finding(kind="profanity", label="custom phrase", engine="builtin",
                                    start=match.start(), end=match.end(), match=text[match.start():match.end()]))
    findings.sort(key=lambda f: f.start or 0)
    return findings
