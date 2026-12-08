"""
Per-request guardrail context, available anywhere in the answer pipeline.

run_guarded() activates a GuardContext for the duration of one question.
Code deep inside the pipeline uses it for two things:

1. External-LLM PII protection. Every LangChain call to a cloud model
   (tracked_invoke / guarded_invoke) swaps PII in the prompt for stable
   tokens such as [[PAN_1]] before it leaves the server, and swaps the
   real values back into the model's reply - so a question like "loans
   for PAN ABCDE1234F" still produces working SQL, but the cloud provider
   never sees the PAN. Local (Ollama) calls are not touched.
2. Log scrubbing. LLM call logs, query logs and debug prints mask PII.

Both only act in Enforce mode with the corresponding option ticked.
The context object is shared (not copied) with worker threads started via
contextvars.copy_context(), so parallel tracks use the same token vault.
"""
from __future__ import annotations

import re
import threading
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from .detectors import pii as pii_detector
from .masking import mask_text

_current: ContextVar[Optional["GuardContext"]] = ContextVar("saarthi_guardrails", default=None)
_TOKEN_RE = re.compile(r"\[{1,2}([A-Z][A-Z_]*_\d+)\]{1,2}")


class GuardContext:
    def __init__(self, scope_key: str, policy: Dict[str, Any], role: str = "user"):
        self.scope_key = scope_key
        self.policy = policy
        self.role = role
        self.enforce = bool(policy["general"]["enabled"]) and not policy["general"]["monitor_mode"]
        self._lock = threading.Lock()
        self._token_for: Dict[str, str] = {}
        self._value_for: Dict[str, str] = {}
        self._counts: Dict[str, int] = {}
        self.egress_masked = 0
        # Set by input checks that remove text (hidden characters, secrets).
        self.cleaned_question: Optional[str] = None
        # The model answering this request (for tokenizer choice).
        self.model_name: str = ""

    # -- PII detection per policy ----------------------------------------
    def pii_types(self, actions=("mask", "block")) -> List[str]:
        entities = self.policy["pii"]["entities"]
        return [name for name, cfg in entities.items() if cfg["enabled"] and cfg["action"] in actions]

    def detect_pii(self, text: str, actions=("mask", "block")):
        pii = self.policy["pii"]
        if not pii["enabled"] or not text:
            return []
        patterns = [p for p in pii["custom_patterns"] if p["action"] in actions]
        return pii_detector.detect(text, enabled_types=self.pii_types(actions),
                                   custom_patterns=patterns, allow_list=pii["allow_list"])

    # -- tokenisation for external LLMs ------------------------------------
    def _token(self, label: str, value: str) -> str:
        with self._lock:
            if value in self._token_for:
                return self._token_for[value]
            tag = re.sub(r"[^A-Z]", "_", label.split(":", 1)[-1].upper()).strip("_") or "PII"
            self._counts[tag] = self._counts.get(tag, 0) + 1
            token = f"{tag}_{self._counts[tag]}"
            self._token_for[value] = token
            self._value_for[token] = value
            return token

    def tokenise(self, text: str) -> str:
        findings = self.detect_pii(text)
        if not findings:
            return text
        out, cursor = [], 0
        for f in findings:
            out.append(text[cursor:f.start])
            out.append(f"[[{self._token(f.label, f.match or text[f.start:f.end])}]]")
            cursor = f.end
            self.egress_masked += 1
        out.append(text[cursor:])
        return "".join(out)

    def restore(self, text: str) -> str:
        if not text or not self._value_for:
            return text
        return _TOKEN_RE.sub(lambda m: self._value_for.get(m.group(1), m.group(0)), text)

    @property
    def protects_egress(self) -> bool:
        pii = self.policy["pii"]
        return self.enforce and pii["enabled"] and pii["apply"]["external_llm"]

    @property
    def scrubs_logs(self) -> bool:
        pii = self.policy["pii"]
        return self.enforce and pii["enabled"] and pii["apply"]["logs"]


# ---------------------------------------------------------------------------
# Activation
# ---------------------------------------------------------------------------

def activate(ctx: GuardContext):
    return _current.set(ctx)


def deactivate(token) -> None:
    _current.reset(token)


def current() -> Optional[GuardContext]:
    return _current.get()


# ---------------------------------------------------------------------------
# LLM call hooks
# ---------------------------------------------------------------------------

def _map_content(content: Any, fn) -> Any:
    if isinstance(content, str):
        return fn(content)
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                part = {**part, "text": fn(part["text"])}
            elif isinstance(part, str):
                part = fn(part)
            out.append(part)
        return out
    return content


def protect_messages(messages: Any, provider: Optional[str] = None) -> Any:
    """Prompt with PII tokenised, for a call to an external model."""
    ctx = current()
    if ctx is None or not ctx.protects_egress or str(provider or "").lower() == "ollama":
        return messages
    try:
        if isinstance(messages, str):
            return ctx.tokenise(messages)
        if isinstance(messages, list):
            out = []
            for m in messages:
                if hasattr(m, "content") and hasattr(m, "model_copy"):
                    out.append(m.model_copy(update={"content": _map_content(m.content, ctx.tokenise)}))
                elif isinstance(m, dict) and "content" in m:
                    out.append({**m, "content": _map_content(m["content"], ctx.tokenise)})
                elif isinstance(m, tuple) and len(m) == 2 and isinstance(m[1], str):
                    out.append((m[0], ctx.tokenise(m[1])))
                else:
                    out.append(m)
            return out
        if hasattr(messages, "to_messages"):
            return protect_messages(messages.to_messages(), provider)
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not tokenise prompt PII: {e}")
    return messages


def _restore_value(ctx: GuardContext, value: Any) -> Any:
    if isinstance(value, str):
        return ctx.restore(value)
    if isinstance(value, dict):
        return {k: _restore_value(ctx, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_restore_value(ctx, v) for v in value]
    return value


def restore_response(response: Any) -> Any:
    """Puts real values back into a model reply (text and tool-call args)."""
    ctx = current()
    if ctx is None or not ctx._value_for:
        return response
    try:
        if isinstance(response, str):
            return ctx.restore(response)
        updates = {}
        if hasattr(response, "content"):
            updates["content"] = _map_content(response.content, ctx.restore)
        tool_calls = getattr(response, "tool_calls", None)
        if tool_calls:
            updates["tool_calls"] = [{**tc, "args": _restore_value(ctx, tc.get("args"))} for tc in tool_calls]
        if updates and hasattr(response, "model_copy"):
            return response.model_copy(update=updates)
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not restore tokenised PII in a reply: {e}")
    return response


def guarded_invoke(llm, messages, provider: Optional[str] = "external"):
    """`llm.invoke(messages)` with external-LLM PII protection, for call
    sites that don't go through tracked_invoke."""
    return restore_response(llm.invoke(protect_messages(messages, provider)))


def scrub_for_log(text: Any) -> Any:
    """Masks PII in text bound for a log (only while a guarded request with
    log scrubbing is active)."""
    ctx = current()
    if ctx is None or not ctx.scrubs_logs or not isinstance(text, str) or not text:
        return text
    try:
        return mask_text(text, ctx.detect_pii(text, actions=("mask", "block")))
    except Exception:
        return text


# ---------------------------------------------------------------------------
# Generation settings (hallucination prevention)
# ---------------------------------------------------------------------------

GROUNDING_RULES = (
    "When answering from the data, documents or API results provided to you, use only what they "
    "contain: if they do not hold the answer, say so plainly instead of estimating, never invent "
    "figures, names or dates, and state numbers exactly as they appear in the data. For a "
    "general-knowledge question that needs no data source, answer normally, but never state "
    "figures about the user's own organisation that no data source provided."
)


def answer_rules() -> str:
    """Extra grounding rules for answer-writing prompts ("" when off)."""
    ctx = current()
    if ctx is None or not ctx.enforce or not ctx.policy["hallucination"]["strict_prompt"]["enabled"]:
        return ""
    return "\n\nGROUNDING RULES (set by your organisation's administrator):\n" + GROUNDING_RULES


def synthesis_temperature(default: float) -> float:
    """Temperature for answer-writing calls: the admin's low-creativity
    setting when ticked, else `default`."""
    ctx = current()
    if ctx is None or not ctx.enforce:
        return default
    setting = ctx.policy["hallucination"]["low_temperature"]
    return float(setting["temperature"]) if setting["enabled"] else default
