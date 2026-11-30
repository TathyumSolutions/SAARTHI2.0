"""
Runs a guardrail capability on the engine(s) the policy selected for it.

- Built-in engines run in-process.
- Cloud engines are looked up from the tenant's enabled provider
  connections, called with the policy's timeout, and their results are
  cached (same text, same engine) for the configured minutes.
- One service call answers every kind the policy needs from that engine
  at that stage (e.g. AWS returns PII, toxicity and prompt-attack results
  together), so a request never sends the same text twice.
- A second engine can be added per check: "any" flags when either engine
  flags, "all" only when both do.
- When a cloud engine fails or times out the policy decides: fall back to
  the built-in engine, allow, or block (fail-closed).
- With "mask PII before sending text to a cloud guardrail" ticked, text
  bound for non-PII cloud checks is PII-masked with the built-in detector
  first.
"""
from __future__ import annotations

import copy
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from ..findings import Finding
from .base import GuardrailProvider, ProviderError

_EXECUTOR = ThreadPoolExecutor(max_workers=8, thread_name_prefix="guardrail-provider")
_RESULT_CACHE: Dict[str, Tuple[float, List[Finding]]] = {}
_RESULT_CACHE_LOCK = threading.Lock()
_RESULT_CACHE_MAX = 2000

# capability name (policy) -> finding kind
KIND_FOR_CAPABILITY = {
    "pii": "pii", "profanity": "profanity", "toxicity": "toxicity", "injection": "injection",
    "topics": "topic", "grounding": "grounding", "protected_material": "protected_material",
    "malicious_url": "malicious_url",
}


def provider_classes() -> Dict[str, type]:
    from .aws_bedrock import AwsBedrockGuardrails
    from .azure_content_safety import AzureContentSafety
    from .azure_language import AzureLanguagePii
    from .gcp_model_armor import GcpModelArmor
    from .gcp_sdp import GcpSensitiveDataProtection
    from .llama_guard import LlamaGuard
    from .openai_moderation import OpenAIModeration
    return {cls.provider_type: cls for cls in (
        AwsBedrockGuardrails, AzureContentSafety, AzureLanguagePii, GcpModelArmor,
        GcpSensitiveDataProtection, OpenAIModeration, LlamaGuard,
    )}


def decrypt_secrets(secrets_enc: Optional[str]) -> Dict[str, Any]:
    if not secrets_enc:
        return {}
    from app.utils.crypto import decrypt
    try:
        data = json.loads(decrypt(secrets_enc) or "{}")
        return data if isinstance(data, dict) else {}
    except (ValueError, TypeError):
        return {}


def build_provider(provider_type: str, config: Dict[str, Any], secrets: Dict[str, Any],
                   timeout_ms: int) -> GuardrailProvider:
    cls = provider_classes().get(provider_type)
    if cls is None:
        raise ProviderError(f"Unknown provider '{provider_type}'")
    return cls(config, secrets, timeout=max(0.2, timeout_ms / 1000.0))


def load_connections(scope_key: str) -> Dict[str, Any]:
    """Enabled provider rows for a tenant, keyed by provider_type."""
    try:
        from app.models.guardrail_provider import GuardrailProvider as Row
        rows = Row.query.filter_by(scope_key=scope_key, enabled=True).all()
        return {r.provider_type: r for r in rows}
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not load provider connections for {scope_key}: {e}")
        return {}


def _engine_kinds(policy: Dict[str, Any], engine: str, stage: str) -> Set[str]:
    """Every finding kind the policy wants from `engine` at `stage`."""
    p, h, l, s = policy["pii"], policy["hallucination"], policy["language"], policy["prompt_safety"]
    blocks = [
        ("pii", p, p["enabled"] and (stage == "output" or p["apply"]["input"])),
        ("profanity", l, l["output" if stage == "output" else "input"]["enabled"]),
        ("toxicity", l["toxicity"], l["toxicity"]["enabled"]),
        ("injection", s["injection"], s["injection"]["enabled"]),
        ("topic", s["topics"], s["topics"]["enabled"]),
        ("protected_material", s["protected_material"], s["protected_material"]["enabled"] and stage == "output"),
        ("malicious_url", s["malicious_urls"], s["malicious_urls"]["enabled"]),
        ("grounding", h["faithfulness_judge"], h["faithfulness_judge"]["enabled"] and stage == "output"),
        ("grounding", h["relevance_judge"], h["relevance_judge"]["enabled"] and stage == "output"),
    ]
    return {kind for kind, block, on in blocks if on and engine in (block.get("engine"), block.get("second_engine"))}


class EngineRunner:
    """Per-request access to a tenant's guardrail engines."""

    def __init__(self, scope_key: str, policy: Dict[str, Any],
                 builtin_pii_masker: Optional[Callable[[str], str]] = None):
        self.scope_key = scope_key
        self.policy = policy
        self.settings = policy["providers"]
        self._connections: Optional[Dict[str, Any]] = None
        self._mask = builtin_pii_masker
        self.errors: List[str] = []

    @property
    def connections(self) -> Dict[str, Any]:
        if self._connections is None:
            self._connections = load_connections(self.scope_key)
        return self._connections

    # ------------------------------------------------------------------
    def _cache_key(self, engine: str, stage: str, kinds: Set[str], text: str, question: str,
                   context: Optional[List[str]], options: Dict[str, Any]) -> str:
        digest = hashlib.sha256()
        for part in (text, question, "\x1f".join(context or []), json.dumps(options, sort_keys=True)):
            digest.update((part or "").encode("utf-8", "ignore"))
            digest.update(b"\x1e")
        return f"{self.scope_key}|{engine}|{stage}|{','.join(sorted(kinds))}|{digest.hexdigest()}"

    def _call_cloud(self, engine: str, kind: str, stage: str, text: str, question: str,
                    context: Optional[List[str]], options: Dict[str, Any]) -> List[Finding]:
        row = self.connections.get(engine)
        if row is None:
            raise ProviderError(f"{engine} is not connected (enable it under Providers)")
        kinds = _engine_kinds(self.policy, engine, stage) | {kind}
        provider = build_provider(engine, row.config or {}, decrypt_secrets(row.secrets_enc),
                                  int(self.settings["timeout_ms"]))
        kinds &= provider.capabilities
        cache_cfg = self.settings["cache"]
        key = self._cache_key(engine, stage, kinds, text, question, context, options)
        if cache_cfg["enabled"] and cache_cfg["minutes"] > 0:
            with _RESULT_CACHE_LOCK:
                hit = _RESULT_CACHE.get(key)
                if hit and time.monotonic() - hit[0] < cache_cfg["minutes"] * 60:
                    return copy.deepcopy(hit[1])
        future = _EXECUTOR.submit(provider.scan, text, stage, wanted=kinds, question=question,
                                  context=context, options=options)
        try:
            findings = future.result(timeout=self.settings["timeout_ms"] / 1000.0 + 0.5)
        except FutureTimeout as e:
            raise ProviderError(f"{provider.label} timed out after {self.settings['timeout_ms']} ms") from e
        if cache_cfg["enabled"] and cache_cfg["minutes"] > 0:
            with _RESULT_CACHE_LOCK:
                if len(_RESULT_CACHE) >= _RESULT_CACHE_MAX:
                    _RESULT_CACHE.clear()
                _RESULT_CACHE[key] = (time.monotonic(), copy.deepcopy(findings))
        return findings

    def _one_engine(self, engine: str, capability: str, stage: str, text: str, question: str,
                    context: Optional[List[str]], options: Dict[str, Any],
                    builtin: Optional[Callable[[str], List[Finding]]]) -> Tuple[List[Finding], str, Optional[str]]:
        kind = KIND_FOR_CAPABILITY[capability]
        if engine.startswith("builtin"):
            return (builtin(engine) if builtin else []), engine, None
        send_text, send_question, send_context = text, question, context
        if self.settings["mask_before_cloud"] and capability != "pii" and self._mask:
            send_text = self._mask(text)
            send_question = self._mask(question) if question else question
            send_context = [self._mask(c) for c in context] if context else context
        try:
            findings = self._call_cloud(engine, kind, stage, send_text, send_question, send_context, options)
            return [f for f in findings if f.kind == kind], engine, None
        except Exception as e:
            message = str(e)[:300]
            self.errors.append(message)
            failure = self.settings["on_failure"]
            if failure == "builtin" and builtin:
                fallback = "builtin_llm" if capability == "grounding" else "builtin"
                try:
                    return builtin(fallback), f"{fallback} (fallback)", message
                except Exception as inner:
                    return [], engine, f"{message}; fallback failed: {inner}"
            if failure == "block":
                return [Finding(kind=kind, label="guardrail provider unavailable", engine=engine,
                                detail={"fail_closed": True, "error": message})], engine, message
            return [], engine, message

    def run(self, capability: str, block: Dict[str, Any], stage: str, text: str, *,
            question: str = "", context: Optional[List[str]] = None, options: Optional[Dict[str, Any]] = None,
            builtin: Optional[Callable[[str], List[Finding]]] = None) -> Tuple[List[Finding], str, Optional[str]]:
        """(findings, engine label, error) for one check."""
        options = options or {}
        engines = [block.get("engine")] + ([block["second_engine"]] if block.get("second_engine") else [])
        results = [self._one_engine(e, capability, stage, text, question, context, options, builtin)
                   for e in engines if e]
        if not results:
            return [], "", None
        label = " + ".join(r[1] for r in results)
        errors = "; ".join(r[2] for r in results if r[2]) or None
        if len(results) > 1 and block.get("combine") == "all" and not all(r[0] for r in results):
            return [], label, errors
        findings = [f for r in results for f in r[0]]
        return findings, label, errors

    def test(self, provider_type: str, config: Dict[str, Any], secrets: Dict[str, Any]) -> str:
        provider = build_provider(provider_type, config, secrets, int(self.settings["timeout_ms"]))
        future = _EXECUTOR.submit(provider.test_connection)
        try:
            return future.result(timeout=max(5.0, self.settings["timeout_ms"] / 1000.0 + 2))
        except FutureTimeout as e:
            raise ProviderError(f"{provider.label} timed out") from e


def clear_cache() -> None:
    with _RESULT_CACHE_LOCK:
        _RESULT_CACHE.clear()
