"""
Per-request guardrail context, available anywhere in the answer pipeline.

run_guarded() activates a GuardContext for the duration of one question.
Code deep inside the pipeline uses it for two things:

1. External-LLM PII protection. Every LangChain call to a cloud model
   (tracked_invoke) swaps PII in the prompt for stable
   tokens such as [[PAN_1]] before it leaves the server, and swaps the
   real values back into the model's reply - so a question like "loans
   for PAN ABCDE1234F" still produces working SQL, but the cloud provider
   never sees the PAN. Local (Ollama) calls get the real values.
   Names and addresses have no recognisable pattern, so they are found by
   column instead: code that puts data rows or sample values into a prompt
   passes them through protect_rows() / protect_values() / protect_json()
   first. A value tokenised once is tokenised everywhere in that question.
2. Log scrubbing. LLM call logs, query logs and debug prints mask PII.

Both only act in Enforce mode with the corresponding option ticked.
The context object is shared (not copied) with worker threads started via
contextvars.copy_context(), so parallel tracks use the same token vault.
"""
from __future__ import annotations

import copy
import json
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Dict, List, Optional

from .detectors import pii as pii_detector
from .masking import mask_text

_current: ContextVar[Optional["GuardContext"]] = ContextVar("saarthi_guardrails", default=None)
MAX_KNOWN_VALUES = 3000
_TOKEN_RE = re.compile(r"\[{1,2}([A-Z][A-Z_]*_\d+)\]{1,2}")


class GuardContext:
    def __init__(self, scope_key: str, policy: Dict[str, Any], role: str = "user"):
        self.scope_key = scope_key
        self.policy = policy
        self.role = role
        self.enforce = bool(policy["general"]["enabled"]) and not policy["general"]["monitor_mode"]
        self._lock = threading.RLock()
        self._token_for: Dict[str, str] = {}
        self._value_for: Dict[str, str] = {}
        self._counts: Dict[str, int] = {}
        self.egress_masked = 0
        self._aliases: Dict[str, str] = {}
        self._known_regex, self._known_size = None, 0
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
            if "'" in value:      # the same value as it appears inside SQL
                self._token_for.setdefault(value.replace("'", "''"), token)
            self._value_for[token] = value
            return token

    def _tokenise_known(self, text: str) -> str:
        """Values already tokenised in this question, wherever they appear."""
        with self._lock:
            if len(self._token_for) != self._known_size:
                values = [v for v in list(self._token_for)[:MAX_KNOWN_VALUES] if len(v) >= 4]
                values.sort(key=len, reverse=True)
                self._known_regex = re.compile(
                    r"(?<!\w)(?:" + "|".join(map(re.escape, values)) + r")(?!\w)") if values else None
                self._known_size = len(self._token_for)
            regex = self._known_regex
        return regex.sub(lambda m: f"[[{self._token_for[m.group(0)]}]]", text) if regex else text

    def tokenise(self, text: str) -> str:
        text = self._tokenise_known(text)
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

    def restore(self, text: str, sql: bool = False, as_json: bool = False) -> str:
        if not text or not self._value_for:
            return text

        def value(match):
            real = self._value_for.get(match.group(1))
            if real is None:
                return match.group(0)
            if sql:                  # a quote in the data must not end the SQL string
                real = real.replace("'", "''")
            return json.dumps(real, ensure_ascii=False)[1:-1] if as_json else real
        return _TOKEN_RE.sub(value, text)

    # -- data rows, by column ----------------------------------------------
    def column_label(self, column: Any) -> Optional[str]:
        return self._aliases.get(str(column or "").lower()) or pii_detector.egress_column_type(column)

    def learn_aliases(self, sql: str) -> None:
        """SELECT full_name AS top_performer -> top_performer holds names."""
        for expression, alias in re.findall(r'([^,]*?)\bAS\s+"?([A-Za-z_]\w*)"?', sql or "", re.I):
            if re.search(r"\b(count|sum|avg)\s*\(", expression, re.I):
                continue
            label = next(filter(None, (self.column_label(w) for w in re.findall(r"[A-Za-z_]\w*", expression))), None)
            if label:
                self._aliases[alias.lower()] = label

    def token_cell(self, label: Optional[str], value: Any) -> Any:
        if label is None or value is None or isinstance(value, bool) or value != value or value == "":
            return value
        if label == "person_name" and not isinstance(value, str):
            return value             # a number in "customer" is a count or an id
        if isinstance(value, str) and _TOKEN_RE.fullmatch(value):
            return value
        if isinstance(value, float) and value.is_integer():
            value = int(value)       # a phone column pandas read as float
        return f"[[{self._token(label, str(value))}]]"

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


@contextmanager
def guard_scope(ctx: GuardContext):
    token = activate(ctx)
    try:
        yield ctx
    finally:
        deactivate(token)


# ---------------------------------------------------------------------------
# For code that builds prompts from data. All are no-ops unless PII sent to
# cloud models is being protected for this question.
# ---------------------------------------------------------------------------

def _protecting() -> Optional[GuardContext]:
    ctx = current()
    return ctx if ctx is not None and ctx.protects_egress else None


def learn_aliases(sql: str) -> None:
    ctx = _protecting()
    if ctx:
        ctx.learn_aliases(sql)


def protect_rows(rows: Any) -> Any:
    ctx = _protecting()
    if not ctx or not rows:
        return rows
    labels = {c: ctx.column_label(c) for row in rows for c in row}
    return [{c: ctx.token_cell(labels[c], v) for c, v in row.items()} for row in rows]


def protect_values(column: Any, values: Any) -> list:
    ctx = _protecting()
    label = ctx.column_label(column) if ctx else None
    return [ctx.token_cell(label, v) for v in values or []] if label else list(values or [])


def protect_json(data: Any, key: Any = None) -> Any:
    """Any nested JSON; dictionary keys are treated as column names."""
    ctx = _protecting()
    if not ctx:
        return data
    if isinstance(data, dict):
        return {k: protect_json(v, k) for k, v in data.items()}
    if isinstance(data, list):
        return [protect_json(v, key) for v in data]
    return ctx.token_cell(ctx.column_label(key), data)


def protect_columns(columns: Any) -> list:
    """Copies of schema column entries with their sample values protected."""
    return [{**c, **{f: protect_values(c.get("name"), c[f]) for f in ("sample_values", "example_values") if c.get(f)}}
            if isinstance(c, dict) else c for c in columns or []]


def protect_router_config(config: Any) -> Any:
    """The router's data-source menu, with sample values protected."""
    if not _protecting() or not isinstance(config, dict):
        return config
    config = dict(config)
    menu = config["routing_menu"] = dict(config.get("routing_menu") or {})
    sources = menu["datasources"] = dict(menu.get("datasources") or {})
    for name in ("DB", "SPREADSHEET"):
        tables = (sources.get(name) or {}).get("tables")
        if isinstance(tables, dict):
            sources[name] = {**sources[name], "tables": {
                t: {**info, "columns": protect_columns(info["columns"])}
                if isinstance(info, dict) and isinstance(info.get("columns"), list) else info
                for t, info in tables.items()}}
    return config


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
        # Never send the prompt unprotected: this question fails instead.
        raise RuntimeError(f"PII protection failed, so nothing was sent to the cloud model: {e}") from e
    return messages


def restore_prompt(text: Any) -> Any:
    """A prompt for a local model: it runs on the organisation's own server,
    so values tokenised while the prompt was built are put back."""
    ctx = current()
    if ctx is None or not ctx._value_for:
        return text
    if isinstance(text, list):
        return [m.model_copy(update={"content": _map_content(m.content, ctx.restore)}) if hasattr(m, "model_copy") else m
                for m in text]
    return ctx.restore(text) if isinstance(text, str) else text


# Replies that are parsed as JSON or run as SQL need the real value escaped.
_JSON_REPLIES = {"query_sense.plan", "query_formatter.insights", "data_insight.generate", "spreadsheet.plan",
                 "router.result_combiner", "router.decision", "metamind.column_semantics", "alerts.rule_parse"}
_SQL_REPLIES = {"sql_generator.generate_sql", "query_sense.plan"}


def _restore_value(ctx: GuardContext, value: Any) -> Any:
    if isinstance(value, str):
        return ctx.restore(value)
    if isinstance(value, dict):
        return {k: _restore_value(ctx, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_restore_value(ctx, v) for v in value]
    return value


def restore_response(response: Any, purpose: str = "") -> Any:
    """Puts real values back into a model reply (text and tool-call args)."""
    ctx = current()
    if ctx is None or not ctx._value_for:
        return response
    purpose = purpose.removesuffix(".fallback")

    def restore(text):
        return ctx.restore(text, sql=purpose in _SQL_REPLIES, as_json=purpose in _JSON_REPLIES)
    try:
        if isinstance(response, str):
            return restore(response)
        updates = {}
        if hasattr(response, "content"):
            updates["content"] = _map_content(response.content, restore)
        tool_calls = getattr(response, "tool_calls", None)
        if tool_calls:
            updates["tool_calls"] = [{**tc, "args": _restore_value(ctx, tc.get("args"))} for tc in tool_calls]
        if updates and hasattr(response, "model_copy"):
            return response.model_copy(update=updates)
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not restore tokenised PII in a reply: {e}")
    return response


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
