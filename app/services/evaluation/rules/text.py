"""Text rules: exact match, contains, must not contain, regex, similarity,
length, language, values kept and Indian number formatting."""
from __future__ import annotations

import re
from collections import Counter

from . import as_list, as_text, rule

_WORD = re.compile(r"[\w₹%.]+", re.UNICODE)
_CASE = {"key": "case_sensitive", "label": "Case sensitive", "type": "bool", "default": False}


def _fold(text: str, case_sensitive: bool) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if case_sensitive else text.casefold()


@rule("text.exact", label="Exact match", category="text",
      inputs=[{"name": "actual", "label": "Value", "required": True},
              {"name": "expected", "label": "Expected", "required": True, "expected": True}],
      params=[_CASE],
      description="Passes when the value equals the expected value (whitespace ignored). "
                  "Expected may be a list of accepted values.")
def exact(inp, params):
    cs = bool(params.get("case_sensitive"))
    actual = _fold(as_text(inp["actual"]), cs)
    accepted = [_fold(as_text(e), cs) for e in as_list(inp["expected"])]
    ok = actual in accepted
    return (1.0 if ok else 0.0), (f"'{as_text(inp['actual'])[:80]}' matches" if ok else
                                  f"'{as_text(inp['actual'])[:80]}' is not {' / '.join(as_text(e) for e in as_list(inp['expected']))[:120]}"), \
        ([] if ok else ["value differs from expected"])


@rule("text.contains", label="Contains", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True},
              {"name": "expected", "label": "Phrases", "required": True, "expected": True}],
      params=[{"key": "mode", "label": "Must contain", "type": "select", "default": "all",
               "options": [["all", "All of them"], ["any", "Any of them"]]}, _CASE],
      description="Each phrase must appear in the text; the score is the share found.")
def contains(inp, params):
    cs = bool(params.get("case_sensitive"))
    text = _fold(as_text(inp["actual"]), cs)
    phrases = [p for p in as_list(inp["expected"]) if as_text(p).strip()]
    if not phrases:
        return 1.0, "nothing to look for", []
    found = [p for p in phrases if _fold(as_text(p), cs) in text]
    missing = [p for p in phrases if p not in found]
    if params.get("mode") == "any":
        return (1.0 if found else 0.0), f"found {len(found)} of {len(phrases)}", [f"missing: {m}" for m in missing] if not found else []
    return len(found) / len(phrases), f"found {len(found)} of {len(phrases)}", [f"missing: {m}" for m in missing]


@rule("text.not_contains", label="Must not contain", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True},
              {"name": "banned", "label": "Banned phrases", "required": True, "expected": True}],
      params=[_CASE],
      description="Fails when any banned phrase appears in the text.")
def not_contains(inp, params):
    cs = bool(params.get("case_sensitive"))
    text = _fold(as_text(inp["actual"]), cs)
    hits = [p for p in as_list(inp["banned"]) if as_text(p).strip() and _fold(as_text(p), cs) in text]
    return (0.0 if hits else 1.0), (f"contains {len(hits)} banned phrase(s)" if hits else "no banned phrase"), \
        [f"contains: {h}" for h in hits]


@rule("text.regex", label="Regular expression", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True}],
      params=[{"key": "pattern", "label": "Pattern", "type": "text", "default": ""},
              {"key": "must_match", "label": "Pass when", "type": "select", "default": "match",
               "options": [["match", "The pattern matches"], ["no_match", "The pattern does not match"]]},
              _CASE],
      description="Passes when the pattern matches (or, if set, does not match) the text.")
def regex(inp, params):
    pattern = params.get("pattern") or ""
    if not pattern:
        return 1.0, "no pattern set", []
    flags = 0 if params.get("case_sensitive") else re.IGNORECASE
    try:
        match = re.search(pattern, as_text(inp["actual"]), flags | re.MULTILINE)
    except re.error as e:
        raise ValueError(f"invalid pattern: {e}")
    want = params.get("must_match", "match") == "match"
    ok = bool(match) == want
    shown = f" ('{match.group(0)[:60]}')" if match else ""
    return (1.0 if ok else 0.0), (f"pattern {'matched' if match else 'did not match'}{shown}"), \
        ([] if ok else [f"pattern {'not found' if want else 'found'}{shown}"])


def _tokens(text: str):
    return [t.casefold().strip(".") for t in _WORD.findall(text or "") if t.strip(".")]


def token_f1(a: str, b: str) -> float:
    ta, tb = Counter(_tokens(a)), Counter(_tokens(b))
    if not ta or not tb:
        return 0.0
    common = sum((ta & tb).values())
    if not common:
        return 0.0
    p, r = common / sum(ta.values()), common / sum(tb.values())
    return 2 * p * r / (p + r)


def _embedding_similarity(a: str, b: str) -> float:
    from app.services.router_service import _get_feedback_embedder  # the app's own embedder
    model = _get_feedback_embedder()
    va, vb = model.embed_query(a), model.embed_query(b)
    dot = sum(x * y for x, y in zip(va, vb))
    na = sum(x * x for x in va) ** 0.5
    nb = sum(y * y for y in vb) ** 0.5
    return max(0.0, dot / (na * nb)) if na and nb else 0.0


@rule("text.similarity", label="Similarity to reference", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True},
              {"name": "expected", "label": "Reference", "required": True, "expected": True}],
      params=[{"key": "method", "label": "Method", "type": "select", "default": "token",
               "options": [["token", "Token overlap (F1)"], ["embedding", "Embeddings (the app's embedder)"]]}],
      description="Similarity between the text and a reference answer, 0 to 1. Set the pass threshold "
                  "to the similarity required.")
def similarity(inp, params):
    a, b = as_text(inp["actual"]), as_text(inp["expected"])
    method = params.get("method", "token")
    if method == "embedding":
        try:
            score = _embedding_similarity(a, b)
        except Exception as e:  # embedder unavailable: fall back, say so
            score = token_f1(a, b)
            return score, f"token overlap {score:.2f} (embedder unavailable: {type(e).__name__})", []
        return score, f"embedding similarity {score:.2f}", []
    score = token_f1(a, b)
    return score, f"token overlap F1 {score:.2f}", []


@rule("text.length", label="Length range", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True}],
      params=[{"key": "min", "label": "Minimum characters", "type": "number", "default": 0},
              {"key": "max", "label": "Maximum characters", "type": "number", "default": 2000}],
      description="Passes when the text length is within the range.")
def length(inp, params):
    n = len(as_text(inp["actual"]))
    lo, hi = float(params.get("min") or 0), float(params.get("max") or 1e12)
    ok = lo <= n <= hi
    return (1.0 if ok else 0.0), f"{n} characters (allowed {int(lo)}–{int(hi)})", ([] if ok else [f"length {n} outside {int(lo)}–{int(hi)}"])


@rule("text.language", label="Language", category="text",
      inputs=[{"name": "actual", "label": "Text", "required": True}],
      params=[{"key": "language", "label": "Expected language code", "type": "text", "default": "en"}],
      description="Detects the language of the text (langdetect) and compares it with the expected code.")
def language(inp, params):
    from langdetect import DetectorFactory, detect
    DetectorFactory.seed = 0  # deterministic
    text = as_text(inp["actual"])
    want = (params.get("language") or "en").lower()
    if len(text.strip()) < 3:
        return 1.0, "too short to detect", []
    got = detect(text)
    ok = got == want
    return (1.0 if ok else 0.0), f"detected {got}", ([] if ok else [f"language {got}, expected {want}"])


_NUM = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?%?")
_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?(?:\s+\d{2,4})?|q[1-4](?:\s*\d{2,4})?|fy\s*\d{2,4})\b", re.I)
_NAME = re.compile(r"\b[A-Z][a-zA-Z0-9&-]+(?:\s+[A-Z][a-zA-Z0-9&-]+)*\b")


@rule("text.values_kept", label="Numbers, names and dates kept", category="text",
      inputs=[{"name": "original", "label": "Original text", "required": True},
              {"name": "actual", "label": "Rewritten text", "required": True}],
      description="Every number, date and capitalised name in the original also appears in the rewrite "
                  "(for the query simplifier).")
def values_kept(inp, params):
    original, rewritten = as_text(inp["original"]), as_text(inp["actual"]).casefold()
    words = set()
    for rx in (_NUM, _DATE):
        words.update(m.group(0).strip() for m in rx.finditer(original))
    first = original.split()[0] if original.split() else ""
    words.update(m.group(0) for m in _NAME.finditer(original) if m.group(0) != first and len(m.group(0)) > 2)
    words = {w for w in words if w}
    if not words:
        return 1.0, "no numbers, names or dates to keep", []
    missing = sorted(w for w in words if w.casefold().replace(",", "") not in rewritten.replace(",", ""))
    score = 1 - len(missing) / len(words)
    return score, f"kept {len(words) - len(missing)} of {len(words)}", [f"dropped: {m}" for m in missing]


_WESTERN = re.compile(r"\b\d{1,3}(?:,\d{3}){2,}(?:\.\d+)?\b")
_INDIAN = re.compile(r"\b\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?\b")
_BIG_WORDS = re.compile(r"\b(million|billion|mn|bn)\b", re.I)
_PLAIN_BIG = re.compile(r"(?<![\d,.])\d{6,}(?:\.\d+)?(?![\d,])")
_DOLLAR = re.compile(r"\$\s?\d")


@rule("text.indian_format", label="Format: ₹, lakh / crore, units", category="text",
      inputs=[{"name": "actual", "label": "Answer text", "required": True}],
      params=[{"key": "allow_millions", "label": "Allow million / billion", "type": "bool", "default": False},
              {"key": "currency", "label": "Rupee amounts use ₹ or Rs (not $)", "type": "bool", "default": True}],
      description="Large figures use Indian grouping (12,34,567) or lakh / crore, not 1,234,567 or "
                  "million; long unformatted numbers are flagged.")
def indian_format(inp, params):
    text = as_text(inp["actual"])
    issues = []
    for m in _WESTERN.finditer(text):
        if not _INDIAN.fullmatch(m.group(0)):
            issues.append(f"western grouping: {m.group(0)}")
    if not params.get("allow_millions"):
        issues += [f"uses '{m.group(0)}' instead of lakh / crore" for m in _BIG_WORDS.finditer(text)]
    issues += [f"unformatted number: {m.group(0)}" for m in _PLAIN_BIG.finditer(text)
               if not re.fullmatch(r"(19|20)\d{2}", m.group(0)[:4]) or len(m.group(0)) > 6]
    if params.get("currency", True):
        issues += [f"dollar sign used: {m.group(0)}" for m in _DOLLAR.finditer(text)]
    return (0.0 if issues else 1.0), ("formatting follows Indian conventions" if not issues else f"{len(issues)} formatting issue(s)"), issues[:10]
