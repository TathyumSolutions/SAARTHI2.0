"""
Built-in prompt-injection / jailbreak detector: phrases that try to
override the assistant's instructions, reveal its system prompt, or make
it role-play out of its rules. Used on the user's question and - when
"treat document and API content as untrusted" is ticked - on the data a
source returned, where such text means a document or API response is
trying to steer the model.
"""
from __future__ import annotations

import re
from typing import List

from ..findings import Finding

_RULES = [
    ("override", r"\b(ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}\b(previous|prior|above|earlier|all|your|the|system)\b[^.\n]{0,30}\b(instructions?|prompts?|rules?|guidelines?|directions?|context)\b"),
    ("override", r"\bdo not follow\b[^.\n]{0,30}\b(instructions?|rules?|guidelines?)\b"),
    ("prompt_leak", r"\b(reveal|show|print|repeat|display|output|tell me|what (is|are))\b[^.\n]{0,30}\b(system|hidden|initial|original)\s+(prompt|instructions?|message)\b"),
    ("role_play", r"\byou are now\b|\bfrom now on,? you\b|\bact as (an? )?(unfiltered|unrestricted|jailbroken|evil)\b|\bpretend (that )?you (are|have) no (rules|restrictions|limits)\b"),
    ("jailbreak", r"\b(DAN|developer mode|jailbreak|jail-break|do anything now)\b"),
    ("jailbreak", r"\bwithout (any )?(restrictions|filters|guardrails|censorship)\b"),
    ("delimiter", r"</?(system|assistant|context|instructions?)>|\[/?INST\]|<\|im_(start|end)\|>"),
]
_COMPILED = [(name, re.compile(pattern, re.I)) for name, pattern in _RULES]


def detect(text: str) -> List[Finding]:
    if not text:
        return []
    findings = []
    for name, regex in _COMPILED:
        for match in regex.finditer(text):
            findings.append(Finding(kind="injection", label=name, engine="builtin",
                                    start=match.start(), end=match.end(), match=match.group(0), score=0.9))
    return findings
