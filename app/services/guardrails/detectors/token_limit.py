"""
Token counting for the token-limit guardrail and for guardrail usage
metering.

Uses tiktoken when it is installed (o200k_base for GPT-4o-family and
newer OpenAI models, cl100k_base otherwise - a close stand-in for other
providers' tokenizers). Without tiktoken the count is estimated from the
text length (about 4 characters per token), which is what the usage
figures fall back to as well.
"""
from __future__ import annotations

import functools
import math
import re
from typing import Optional

_CHARS_PER_TOKEN = 4.0
# GPT-4o, GPT-4.1, GPT-5 and later, and the o-series.
_O200K_MODELS = re.compile(r"gpt-(4o|4\.1|[5-9]|\d{2})|(^|[/:-])o\d")


@functools.lru_cache(maxsize=4)
def _encoding(name: str):
    try:
        import tiktoken
        return tiktoken.get_encoding(name)
    except Exception:
        return None


def _encoding_name(model_name: Optional[str]) -> str:
    lower = (model_name or "").lower()
    if _O200K_MODELS.search(lower):
        return "o200k_base"
    return "cl100k_base"


def estimate_tokens(text: Optional[str]) -> int:
    """Fast length-based estimate (no tokenizer)."""
    return int(math.ceil(len(text or "") / _CHARS_PER_TOKEN))


def count_tokens(text: Optional[str], model_name: Optional[str] = None) -> int:
    if not text:
        return 0
    encoding = _encoding(_encoding_name(model_name))
    if encoding is None:
        return estimate_tokens(text)
    try:
        return len(encoding.encode(text, disallowed_special=()))
    except Exception:
        return estimate_tokens(text)
