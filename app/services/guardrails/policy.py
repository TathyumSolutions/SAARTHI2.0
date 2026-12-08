"""
Guardrails & Governance policy: the full set of options an admin can set
on Management > Guardrails & Governance, their defaults, validation, and
per-tenant load/save.

Every check runs only when its `enabled` box is ticked. A stored policy
only has to hold what the admin changed - it is deep-merged over
DEFAULT_POLICY on every load, so options added later get their defaults
automatically.

Tenant scope: a company's admins share one policy (scope_key =
company_code); an individual account without a company has its own
(scope_key = "user:<id>").
"""
from __future__ import annotations

import copy
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

# ---------------------------------------------------------------------------
# Catalogs
# ---------------------------------------------------------------------------

# PII types the built-in detector knows. Cloud engines map their own
# entity names onto these keys (see providers/*), anything unmapped is
# reported under "other".
PII_TYPES: Dict[str, str] = {
    "aadhaar": "Aadhaar number",
    "pan": "PAN",
    "phone": "Mobile / phone number",
    "email": "Email address",
    "bank_account": "Bank account number + IFSC",
    "card": "Credit / debit card",
    "upi": "UPI ID",
    "gstin": "GSTIN",
    "passport": "Passport number",
    "voter_id": "Voter ID (EPIC)",
    "driving_licence": "Driving licence",
    "dob": "Date of birth",
    "person_name": "Person names (cloud engines only)",
    "address": "Postal addresses (cloud engines only)",
    "other": "Other PII reported by a cloud engine",
}

ENGINE_LABELS: Dict[str, str] = {
    "builtin": "Built-in",
    "builtin_llm": "Built-in AI judge",
    "aws_bedrock": "AWS Bedrock Guardrails",
    "azure_content_safety": "Azure AI Content Safety",
    "azure_language": "Azure AI Language (PII)",
    "gcp_model_armor": "GCP Model Armor",
    "gcp_sdp": "GCP Sensitive Data Protection",
    "openai_moderation": "OpenAI Moderation",
    "llama_guard": "Llama Guard (Ollama)",
}

# Which engines can perform each capability. "builtin*" engines need no
# provider connection; every other one must be enabled under Providers.
CAPABILITY_ENGINES: Dict[str, List[str]] = {
    "pii": ["builtin", "aws_bedrock", "azure_language", "gcp_sdp", "gcp_model_armor"],
    "profanity": ["builtin", "aws_bedrock", "azure_content_safety"],
    "toxicity": ["aws_bedrock", "azure_content_safety", "gcp_model_armor", "openai_moderation", "llama_guard"],
    "injection": ["builtin", "aws_bedrock", "azure_content_safety", "gcp_model_armor"],
    "topics": ["builtin", "aws_bedrock"],
    "grounding": ["builtin_llm", "aws_bedrock", "azure_content_safety"],
    "protected_material": ["azure_content_safety"],
    "malicious_url": ["gcp_model_armor"],
    "secrets": ["builtin", "gcp_sdp"],
    "bias": ["builtin_llm"],
}

PROVIDER_TYPES: List[str] = [
    "aws_bedrock", "azure_content_safety", "azure_language", "gcp_model_armor",
    "gcp_sdp", "openai_moderation", "llama_guard",
]

ACTION_ORDER = ["allow", "warn", "mask", "regenerate", "block"]


def _engine(capability: str, engine: str) -> Dict[str, Any]:
    return {"engine": engine, "second_engine": "", "combine": "any"}


def _staged(capability: str, engine: str) -> Dict[str, Any]:
    """An engine block whose input and output checks can each run on a
    different engine: "" means "same as engine"."""
    return {**_engine(capability, engine), "input_engine": "", "output_engine": ""}


# Blocks whose engine can differ per stage (see stage_engine()).
STAGED_BLOCKS = (("pii",), ("language",), ("language", "toxicity"), ("prompt_safety", "topics"))


def stage_engine(block: Dict[str, Any], stage: str) -> str:
    """The engine a block uses at `stage` (input | output)."""
    return (block.get(f"{stage}_engine") or block.get("engine") or "") if stage in ("input", "output") \
        else (block.get("engine") or "")


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_POLICY: Dict[str, Any] = {
    # A. General controls
    "general": {
        "enabled": True,
        "monitor_mode": True,
        "apply_to": {"chat": True, "api": True, "alerts": True},
        "show_cot_step": True,
    },
    # B. Hallucination control
    "hallucination": {
        "strict_prompt": {"enabled": True},
        "low_temperature": {"enabled": True, "temperature": 0.0},
        "refuse_when_no_data": {"enabled": True},
        "numeric_check": {"enabled": True, "tolerance_pct": 1.0, "ignore_small_integers_upto": 10},
        "empty_result_check": {"enabled": True},
        "source_attribution": {"enabled": True},
        "faithfulness_judge": {"enabled": False, **_engine("grounding", "builtin_llm"),
                               "judge_model": "", "pass_score": 70, "sample_rate": 100},
        "relevance_judge": {"enabled": False, **_engine("grounding", "builtin_llm"),
                            "judge_model": "", "pass_score": 70, "sample_rate": 100},
        "verified_badge": {"enabled": True},
        "on_fail": "warn",  # warn | regenerate | block
    },
    # C. PII protection
    "pii": {
        "enabled": True,
        **_staged("pii", "builtin"),
        "entities": {
            "aadhaar": {"enabled": True, "action": "mask"},
            "pan": {"enabled": True, "action": "mask"},
            "phone": {"enabled": True, "action": "mask"},
            "email": {"enabled": True, "action": "mask"},
            "bank_account": {"enabled": True, "action": "mask"},
            "card": {"enabled": True, "action": "block"},
            "upi": {"enabled": True, "action": "mask"},
            "gstin": {"enabled": False, "action": "mask"},
            "passport": {"enabled": False, "action": "mask"},
            "voter_id": {"enabled": False, "action": "mask"},
            "driving_licence": {"enabled": False, "action": "mask"},
            "dob": {"enabled": False, "action": "mask"},
            "person_name": {"enabled": False, "action": "mask"},
            "address": {"enabled": False, "action": "mask"},
            "other": {"enabled": False, "action": "mask"},
        },
        "custom_patterns": [],   # [{"name", "pattern", "action"}]
        "allow_list": [],
        "apply": {
            "input": True,          # check the question; "block" types refuse it
            "external_llm": True,   # tokenise PII before it reaches a cloud LLM
            "answer": True,
            "tables": True,         # result tables and Excel exports
            "logs": True,           # Query Logs, LLM Call logs, server logs
            "pii_columns": True,    # mask whole columns named like PII
        },
        "unmasked_roles": {"admin": False, "user": False},
    },
    # D. Language & content safety
    "language": {
        "input": {"enabled": True, "action": "block"},   # block | warn
        "output": {"enabled": True, "action": "mask"},   # mask | block
        **_staged("profanity", "builtin"),
        "languages": {"en": True, "hi": False, "hinglish": False},
        "custom_blocked": [],
        "allowed_terms": [],
        "toxicity": {"enabled": False, **_staged("toxicity", "azure_content_safety"),
                     "apply": {"input": True, "output": True},
                     "sensitivity": "medium", "action": "block"},  # low | medium | high
        "repeat_offenders": {"enabled": False, "threshold": 3, "window_hours": 24, "notify_email": True},
    },
    # E. Prompt safety & scope
    "prompt_safety": {
        "injection": {"enabled": True, **_engine("injection", "builtin"), "action": "block"},  # block | warn
        "untrusted_content": {"enabled": True},
        "topics": {"enabled": False, **_staged("topics", "builtin"), "apply_input": True,
                   "allowed": [], "denied": []},
        "block_data_changes": {"enabled": True},
        "max_length": {"enabled": False, "chars": 2000},
        "protected_material": {"enabled": False, **_engine("protected_material", "azure_content_safety")},
        "malicious_urls": {"enabled": False, **_engine("malicious_url", "gcp_model_armor")},
    },
    # F. Messages, notifications, retention
    "messages": {
        "pii_block": "Your question contains personal or sensitive information that can't be processed. Please remove it and try again.",
        "language_block": "Please rephrase your question without offensive language.",
        "injection_block": "This request looks like an attempt to override Saarthi's instructions, so it wasn't processed.",
        "data_change_block": "Saarthi answers questions about your data but never changes or deletes it.",
        "off_topic": "I can only help with questions about your organisation's data and documents.",
        "too_long": "Your question is too long. Please shorten it and try again.",
        "unsafe_content": "This request can't be processed because it was flagged as unsafe content.",
        "unverified": "Some figures in this answer could not be verified against the retrieved data. Please double-check before relying on them.",
        "no_data": "No matching data was found for this question, so no figures can be given.",
        "answer_blocked": "The answer to this question was withheld because it did not pass Saarthi's safety checks.",
        "secret_block": "Your question appears to contain a password, key or token. Remove it and try again - secrets are never sent to the AI model.",
        "banned_text": "Your question contains text your organisation does not allow. Please rephrase it.",
        "hidden_characters": "Your question contains hidden formatting characters that can change its meaning. Please retype it.",
        "bias_warning": "Part of this answer may attribute an outcome to a personal characteristic such as gender, religion, caste or region. Read it as a description of the data, not a cause.",
    },
    "notifications": {"email_on_block": {"enabled": False, "recipients": []}},
    "retention_days": 90,
    # H. Security guardrails added with the Governance > Security Guardrails screen
    "guards": {
        "secrets_input": {"enabled": True, **_engine("secrets", "builtin"), "action": "block"},    # block | mask | warn
        "secrets_output": {"enabled": True, **_engine("secrets", "builtin"), "action": "mask"},    # mask | block
        "unicode_input": {"enabled": True, "action": "strip"},                                     # strip | block | warn
        "token_limit": {"enabled": False, "max_tokens": 1500, "action": "block"},                  # block | warn
        "substrings_input": {"enabled": False, "items": [], "match": "substring", "case_sensitive": False,
                             "action": "block"},                                                   # block | warn
        "substrings_output": {"enabled": False, "items": [], "match": "substring", "case_sensitive": False,
                              "action": "block"},                                                  # block | mask
        "regex_output": {"enabled": False, "rules": []},       # [{"name", "pattern", "replacement"}]
        "topics_output": {"enabled": False, "action": "block"},                                    # block | warn
        "bias": {"enabled": False, **_engine("bias", "builtin_llm"), "judge_model": "",
                 "pass_score": 70, "sample_rate": 100, "action": "warn"},                          # warn | regenerate | block
    },
    # G. Shared provider settings
    "providers": {
        "timeout_ms": 2000,
        "on_failure": "builtin",   # builtin | allow | block
        "cache": {"enabled": True, "minutes": 10},
        "mask_before_cloud": True,
    },
}

_ENUMS = {
    ("hallucination", "on_fail"): {"warn", "regenerate", "block"},
    ("language", "input", "action"): {"block", "warn"},
    ("language", "output", "action"): {"mask", "block"},
    ("language", "toxicity", "sensitivity"): {"low", "medium", "high"},
    ("language", "toxicity", "action"): {"block", "warn"},
    ("prompt_safety", "injection", "action"): {"block", "warn"},
    ("providers", "on_failure"): {"builtin", "allow", "block"},
    ("guards", "secrets_input", "action"): {"block", "mask", "warn"},
    ("guards", "secrets_output", "action"): {"mask", "block"},
    ("guards", "unicode_input", "action"): {"strip", "block", "warn"},
    ("guards", "token_limit", "action"): {"block", "warn"},
    ("guards", "substrings_input", "action"): {"block", "warn"},
    ("guards", "substrings_input", "match"): {"substring", "word"},
    ("guards", "substrings_output", "action"): {"block", "mask"},
    ("guards", "substrings_output", "match"): {"substring", "word"},
    ("guards", "topics_output", "action"): {"block", "warn"},
    ("guards", "bias", "action"): {"warn", "regenerate", "block"},
}

_RANGES = {
    ("hallucination", "low_temperature", "temperature"): (0.0, 0.3),
    ("hallucination", "numeric_check", "tolerance_pct"): (0.0, 25.0),
    ("hallucination", "numeric_check", "ignore_small_integers_upto"): (0, 1000),
    ("hallucination", "faithfulness_judge", "pass_score"): (0, 100),
    ("hallucination", "faithfulness_judge", "sample_rate"): (0, 100),
    ("hallucination", "relevance_judge", "pass_score"): (0, 100),
    ("hallucination", "relevance_judge", "sample_rate"): (0, 100),
    ("language", "repeat_offenders", "threshold"): (1, 1000),
    ("language", "repeat_offenders", "window_hours"): (1, 24 * 30),
    ("prompt_safety", "max_length", "chars"): (50, 100000),
    ("retention_days",): (1, 3650),
    ("providers", "timeout_ms"): (200, 30000),
    ("providers", "cache", "minutes"): (0, 1440),
    ("guards", "token_limit", "max_tokens"): (16, 200000),
    ("guards", "bias", "pass_score"): (0, 100),
    ("guards", "bias", "sample_rate"): (0, 100),
}

_PII_ACTIONS = {"mask", "block", "allow"}
MAX_LIST_ITEMS = 500
MAX_PATTERN_LEN = 300


class PolicyError(ValueError):
    """Raised for a policy update that can't be saved as given."""


# ---------------------------------------------------------------------------
# Merge / validate
# ---------------------------------------------------------------------------

def deep_merge(base: Dict[str, Any], updates: Dict[str, Any]) -> Dict[str, Any]:
    """Returns a new dict: `updates` laid over `base`, recursively."""
    out = copy.deepcopy(base)
    for key, value in (updates or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _get(d: Dict[str, Any], path: Tuple[str, ...]):
    for key in path:
        d = d[key]
    return d


def _set(d: Dict[str, Any], path: Tuple[str, ...], value) -> None:
    for key in path[:-1]:
        d = d[key]
    d[path[-1]] = value


def _clean_str_list(value, *, lower: bool = False) -> List[str]:
    if isinstance(value, str):
        value = re.split(r"[\n,]+", value)
    if not isinstance(value, list):
        return []
    out, seen = [], set()
    for item in value:
        text = str(item or "").strip()
        if lower:
            text = text.lower()
        if text and text not in seen:
            seen.add(text)
            out.append(text[:200])
    return out[:MAX_LIST_ITEMS]


def _coerce_types(policy: Dict[str, Any], defaults: Dict[str, Any]) -> None:
    """Every leaf takes the default's type; unknown keys are dropped,
    except inside free-form maps (pii.entities is fixed by PII_TYPES)."""
    for key in list(policy.keys()):
        if key not in defaults:
            policy.pop(key)
    for key, default in defaults.items():
        if key not in policy:
            policy[key] = copy.deepcopy(default)
            continue
        value = policy[key]
        if isinstance(default, dict):
            policy[key] = value if isinstance(value, dict) else {}
            _coerce_types(policy[key], default)
        elif isinstance(default, bool):
            policy[key] = value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes", "on")
        elif isinstance(default, (int, float)) and not isinstance(default, bool):
            try:
                policy[key] = type(default)(float(value))
            except (TypeError, ValueError):
                policy[key] = default
        elif isinstance(default, list):
            policy[key] = value if isinstance(value, (list, str)) else default
        elif isinstance(default, str):
            policy[key] = str(value) if value is not None else default


def _validate_engine_block(block: Dict[str, Any], capability: str, label: str,
                           stage_capabilities: Optional[Dict[str, str]] = None) -> None:
    allowed = CAPABILITY_ENGINES[capability]
    if block.get("engine") not in allowed:
        raise PolicyError(f"{label}: engine must be one of {', '.join(allowed)}")
    for stage in ("input", "output"):
        key = f"{stage}_engine"
        if key not in block:
            continue
        stage_allowed = CAPABILITY_ENGINES[(stage_capabilities or {}).get(stage, capability)]
        value = block.get(key) or ""
        if value and value not in stage_allowed:
            raise PolicyError(f"{label} ({stage}): engine must be one of {', '.join(stage_allowed)}")
        block[key] = value
    second = block.get("second_engine") or ""
    if second and (second not in allowed or second == block["engine"]):
        raise PolicyError(f"{label}: second engine must be a different one of {', '.join(allowed)}")
    block["second_engine"] = second
    if block.get("combine") not in ("any", "all"):
        block["combine"] = "any"


def validate_policy(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Full policy (raw laid over defaults) with every value checked.
    Raises PolicyError with a readable message for anything invalid."""
    if not isinstance(raw, dict):
        raise PolicyError("Policy must be a JSON object.")
    policy = deep_merge(DEFAULT_POLICY, raw)
    _coerce_types(policy, DEFAULT_POLICY)

    for path, allowed in _ENUMS.items():
        if _get(policy, path) not in allowed:
            raise PolicyError(f"{'.'.join(path)} must be one of {', '.join(sorted(allowed))}")
    for path, (low, high) in _RANGES.items():
        value = _get(policy, path)
        if not low <= value <= high:
            raise PolicyError(f"{'.'.join(path)} must be between {low} and {high}")

    for name, entity in policy["pii"]["entities"].items():
        if entity.get("action") not in _PII_ACTIONS:
            raise PolicyError(f"pii.entities.{name}.action must be mask, block or allow")

    patterns = []
    for item in policy["pii"]["custom_patterns"][:100]:
        if not isinstance(item, dict):
            raise PolicyError("pii.custom_patterns entries must be objects")
        name = re.sub(r"[^A-Za-z0-9_ -]", "", str(item.get("name") or "")).strip()[:40]
        pattern = str(item.get("pattern") or "")
        action = item.get("action") or "mask"
        if not name and not pattern.strip():
            continue  # a blank row the admin added but never filled in
        if not name or not pattern:
            raise PolicyError("Each custom PII pattern needs a name and a pattern")
        if len(pattern) > MAX_PATTERN_LEN:
            raise PolicyError(f"Custom pattern '{name}' is longer than {MAX_PATTERN_LEN} characters")
        if action not in _PII_ACTIONS:
            raise PolicyError(f"Custom pattern '{name}': action must be mask, block or allow")
        try:
            re.compile(pattern)
        except re.error as e:
            raise PolicyError(f"Custom pattern '{name}' is not a valid regular expression: {e}")
        patterns.append({"name": name, "pattern": pattern, "action": action})
    policy["pii"]["custom_patterns"] = patterns

    policy["pii"]["allow_list"] = _clean_str_list(policy["pii"]["allow_list"])
    policy["language"]["custom_blocked"] = _clean_str_list(policy["language"]["custom_blocked"], lower=True)
    policy["language"]["allowed_terms"] = _clean_str_list(policy["language"]["allowed_terms"], lower=True)
    policy["prompt_safety"]["topics"]["allowed"] = _clean_str_list(policy["prompt_safety"]["topics"]["allowed"], lower=True)
    policy["prompt_safety"]["topics"]["denied"] = _clean_str_list(policy["prompt_safety"]["topics"]["denied"], lower=True)

    recipients = _clean_str_list(policy["notifications"]["email_on_block"]["recipients"], lower=True)
    bad = [r for r in recipients if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", r)]
    if bad:
        raise PolicyError(f"Not a valid email address: {', '.join(bad[:3])}")
    policy["notifications"]["email_on_block"]["recipients"] = recipients

    for key, message in policy["messages"].items():
        message = str(message).strip()[:500]
        policy["messages"][key] = message or DEFAULT_POLICY["messages"][key]

    _validate_engine_block(policy["pii"], "pii", "PII")
    _validate_engine_block(policy["language"], "profanity", "Profanity filter")
    _validate_engine_block(policy["language"]["toxicity"], "toxicity", "Toxicity detection")
    _validate_engine_block(policy["prompt_safety"]["injection"], "injection", "Prompt-injection detection")
    _validate_engine_block(policy["prompt_safety"]["topics"], "topics", "Topic restriction")
    _validate_guards(policy)
    _validate_engine_block(policy["prompt_safety"]["protected_material"], "protected_material", "Protected material")
    _validate_engine_block(policy["prompt_safety"]["malicious_urls"], "malicious_url", "Malicious URLs")
    _validate_engine_block(policy["hallucination"]["faithfulness_judge"], "grounding", "Faithfulness judge")
    _validate_engine_block(policy["hallucination"]["relevance_judge"], "grounding", "Relevance judge")
    for judge in ("faithfulness_judge", "relevance_judge"):
        policy["hallucination"][judge]["judge_model"] = str(policy["hallucination"][judge]["judge_model"]).strip()[:200]
    return policy


def _validate_guards(policy: Dict[str, Any]) -> None:
    guards = policy["guards"]
    _validate_engine_block(guards["secrets_input"], "secrets", "Detect secrets")
    _validate_engine_block(guards["secrets_output"], "secrets", "Secrets in answers")
    _validate_engine_block(guards["bias"], "bias", "Bias")
    guards["bias"]["judge_model"] = str(guards["bias"]["judge_model"]).strip()[:200]
    for key in ("substrings_input", "substrings_output"):
        guards[key]["items"] = _clean_str_list(guards[key]["items"])
    rules = []
    for item in guards["regex_output"]["rules"][:100]:
        if not isinstance(item, dict):
            raise PolicyError("Regex sanitisation rules must be objects")
        name = re.sub(r"[^A-Za-z0-9_ -]", "", str(item.get("name") or "")).strip()[:40]
        pattern = str(item.get("pattern") or "")
        replacement = str(item.get("replacement") if item.get("replacement") is not None else "[REMOVED]")[:100]
        if not name and not pattern.strip():
            continue
        if not name or not pattern:
            raise PolicyError("Each regex sanitisation rule needs a name and a pattern")
        if len(pattern) > MAX_PATTERN_LEN:
            raise PolicyError(f"Regex rule '{name}' is longer than {MAX_PATTERN_LEN} characters")
        try:
            re.compile(pattern)
        except re.error as e:
            raise PolicyError(f"Regex rule '{name}' is not a valid regular expression: {e}")
        rules.append({"name": name, "pattern": pattern, "replacement": replacement})
    guards["regex_output"]["rules"] = rules


def required_providers(policy: Dict[str, Any]) -> List[str]:
    """Provider connections the ticked checks rely on (for warnings)."""
    blocks = [
        (policy["pii"]["enabled"], policy["pii"]),
        (policy["language"]["input"]["enabled"] or policy["language"]["output"]["enabled"], policy["language"]),
        (policy["language"]["toxicity"]["enabled"], policy["language"]["toxicity"]),
        (policy["prompt_safety"]["injection"]["enabled"], policy["prompt_safety"]["injection"]),
        (policy["prompt_safety"]["topics"]["enabled"], policy["prompt_safety"]["topics"]),
        (policy["prompt_safety"]["protected_material"]["enabled"], policy["prompt_safety"]["protected_material"]),
        (policy["prompt_safety"]["malicious_urls"]["enabled"], policy["prompt_safety"]["malicious_urls"]),
        (policy["hallucination"]["faithfulness_judge"]["enabled"], policy["hallucination"]["faithfulness_judge"]),
        (policy["hallucination"]["relevance_judge"]["enabled"], policy["hallucination"]["relevance_judge"]),
        (policy["guards"]["secrets_input"]["enabled"], policy["guards"]["secrets_input"]),
        (policy["guards"]["secrets_output"]["enabled"], policy["guards"]["secrets_output"]),
    ]
    needed = []
    for enabled, block in blocks:
        if not enabled:
            continue
        for engine in (block.get("engine"), block.get("second_engine"), block.get("input_engine"),
                       block.get("output_engine")):
            if engine and engine in PROVIDER_TYPES and engine not in needed:
                needed.append(engine)
    return needed


# ---------------------------------------------------------------------------
# Tenant scope + persistence
# ---------------------------------------------------------------------------

def scope_for(company_code: Optional[str], user_id: Optional[int]) -> str:
    if company_code:
        return str(company_code)
    return f"user:{user_id or 0}"


def scope_for_user(user) -> str:
    return scope_for(getattr(user, "company_code", None), getattr(user, "id", None))


_CACHE_TTL_SECONDS = 30
_cache: Dict[str, Tuple[float, Dict[str, Any], int]] = {}
_cache_lock = threading.Lock()


def invalidate_cache(scope_key: Optional[str] = None) -> None:
    with _cache_lock:
        if scope_key is None:
            _cache.clear()
        else:
            _cache.pop(scope_key, None)


def load_policy(scope_key: str) -> Dict[str, Any]:
    """The tenant's effective policy (defaults when none is saved). Never
    raises - a broken row or DB hiccup falls back to the defaults."""
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(scope_key)
        if hit and now - hit[0] < _CACHE_TTL_SECONDS:
            return copy.deepcopy(hit[1])
    policy, version = copy.deepcopy(DEFAULT_POLICY), 0
    try:
        from app import db
        from app.models.guardrail_policy import GuardrailPolicy
        row = db.session.get(GuardrailPolicy, scope_key)
        if row:
            version = row.version
            try:
                policy = validate_policy(row.policy or {})
            except PolicyError as e:
                print(f"⚠️ [GUARDRAILS] Stored policy for {scope_key} is invalid ({e}); using defaults.")
    except Exception as e:
        print(f"⚠️ [GUARDRAILS] Could not load policy for {scope_key}: {e}")
    with _cache_lock:
        _cache[scope_key] = (now, policy, version)
    return copy.deepcopy(policy)


def policy_version(scope_key: str) -> int:
    load_policy(scope_key)
    with _cache_lock:
        hit = _cache.get(scope_key)
    return hit[2] if hit else 0


def save_policy(scope_key: str, raw: Dict[str, Any], user_id: Optional[int]) -> Tuple[Dict[str, Any], int]:
    """Validates and stores a full policy. Returns (policy, new_version)."""
    from app import db
    from app.models.guardrail_policy import GuardrailPolicy

    policy = validate_policy(raw)
    row = db.session.get(GuardrailPolicy, scope_key)
    if row is None:
        row = GuardrailPolicy(scope_key=scope_key, policy=policy, version=1, updated_by=user_id)
        db.session.add(row)
    else:
        row.policy = policy
        row.version = (row.version or 0) + 1
        row.updated_by = user_id
    db.session.commit()
    invalidate_cache(scope_key)
    return policy, row.version
