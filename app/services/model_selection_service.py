"""Model selection helpers for global and per-step pipeline model resolution."""

from __future__ import annotations

from typing import Dict, List, Optional

from app.models.model_config import ModelConfiguration
from app.utils.crypto import decrypt
from app.models.user_model_pipeline import UserModelPipeline
from app.services.model_registry_service import MODELS_REGISTRY
from app.services.openai_models import is_openai_model_name


PIPELINE_STEPS = [
    {"key": "query_sense", "label": "Query Sense"},
    {"key": "query_simplifier", "label": "Query Simplifier"},
    {"key": "query_validator", "label": "Query Validator"},
    {"key": "sql_generator", "label": "SQL Generator"},
    {"key": "query_formatter", "label": "Query Formatter"},
    {"key": "data_insight_generator", "label": "Data Insight Generator"},
    {"key": "data_visualizer", "label": "Data Visualizer"},
    {"key": "error_diagnosis", "label": "Error Diagnosis"},
]

# Presets are intentionally model-agnostic selectors so owners can tune without hardcoding specific IDs.
RECOMMENDED_PRESET_DEFINITIONS = {
    "open_source": {
        "key": "open_source",
        "label": "Recommended for Open-Source Models",
        "selector": "open_source",
    },
    "paid_api": {
        "key": "paid_api",
        "label": "Recommended for Paid API LLMs",
        "selector": "paid_api",
    },
}


def _is_open_source_model(model_name: str, provider: str) -> bool:
    model = (model_name or "").lower()
    prov = (provider or "").lower()
    return (
        model.startswith("ollama://")
        or "ollama" in prov
        or any(token in model for token in ["llama", "mistral", "mixtral", "qwen", "gemma", "phi"])
    )


def _is_paid_api_model(model_name: str, provider: str) -> bool:
    model = (model_name or "").lower()
    prov = (provider or "").lower()
    return (
        model.startswith("api://")
        or any(token in prov for token in ["openai", "anthropic", "google", "deepseek", "api"])
        or any(token in model for token in ["gpt", "claude", "gemini", "deepseek"])
    )


def _row_company_code(row: ModelConfiguration) -> str:
    settings = row.settings if isinstance(row.settings, dict) else {}
    return str(settings.get("company_code") or "").strip()


def get_available_models(user_id: int = 1, company_code: Optional[str] = None) -> List[Dict[str, str]]:
    rows = ModelConfiguration.query.all()
    # "default_company" is shared by every individual account, so it is not a
    # company: those users see only their own rows.
    if company_code and company_code != "default_company":
        rows = [row for row in rows if _row_company_code(row) == company_code]
    else:
        rows = [row for row in rows if row.user_id == user_id]

    seen = set()
    options: List[Dict[str, str]] = []
    for row in rows:
        if not row.model:
            continue
        key = (row.model, row.provider or "")
        if key in seen:
            continue
        seen.add(key)
        options.append(
            {
                "model": row.model,
                "provider": row.provider or "",
                "name": row.name or row.model,
            }
        )

    options.sort(key=lambda x: (x["provider"], x["model"]))
    return options


def get_global_default_config(user_id: int = 1) -> Optional[ModelConfiguration]:
    config = ModelConfiguration.query.filter_by(name="global_default", user_id=user_id).first()
    if config:
        return config
    # Fallback for legacy/global rows without scoped user ownership separation.
    return ModelConfiguration.query.filter_by(name="global_default").first()


def _bare_model_name(model_name: Optional[str]) -> str:
    """Compare UI model values with registry values without provider prefixes."""
    value = str(model_name or "").strip()
    for prefix in ("ollama://", "api://"):
        if value.startswith(prefix):
            return value[len(prefix):]
    return value


def _runtime_model_name(model_name: Optional[str]) -> Optional[str]:
    """The id the agents route on: "ollama://<name>" for a local model,
    "api://<name>" for a cloud model.

    A bare OpenAI name (saved by presets and auto-fill) used to be returned
    as-is. The agents send a name without a prefix to OpenAI with only
    OPENAI_API_KEY from .env, never the key saved on the model's configuration. Without that .env key, those
    steps failed even though GPT was selected. The api:// form goes through
    resolve_dynamic_llm, which uses the step's own key (see
    get_step_credentials)."""
    value = str(model_name or "").strip()
    if value in MODELS_REGISTRY:
        model_type = MODELS_REGISTRY[value].get("type")
        if model_type == "open_source":
            return f"ollama://{value}"
        if model_type == "api":
            return f"api://{value}"
    if is_openai_model_name(value):
        return f"api://{value}"
    return value or None


def get_user_main_model(user_id: int = 1) -> Optional[str]:
    """The model selected in Settings > Model Selection (also the chat-bar
    model), for requests that don't name one - e.g. /api/v1/chat called
    without "model". Falls back to the global default configuration; None
    when neither is set."""
    pipeline = UserModelPipeline.query.filter_by(user_id=user_id).first()
    if pipeline and pipeline.main_model:
        return _runtime_model_name(pipeline.main_model)
    config = get_global_default_config(user_id=user_id)
    return _runtime_model_name(config.model) if config and config.model else None


def is_local_model_id(model_name: Optional[str]) -> bool:
    """True for a local (Ollama) model, in any form a model id is stored in:
    "ollama://llama2:7b", "api://gpt-4o", or a bare registry name."""
    value = str(model_name or "").strip().lower()
    if value.startswith("ollama://"):
        return True
    if value.startswith("api://"):
        return False
    return (MODELS_REGISTRY.get(_bare_model_name(value)) or {}).get("type") == "open_source"


def same_kind_step_models(step_models, main_model: Optional[str]) -> Dict[str, str]:
    """The per-step overrides that may run under `main_model`: the model
    picked in the chat bar decides the kind, so a step set to the other
    kind (Llama under GPT, GPT under Llama) is dropped and follows the main
    model; so is a step that merely repeats the main model. Same-kind
    choices (GPT-4o-mini for one step under GPT-4o) are kept."""
    if not isinstance(step_models, dict):
        return {}
    if not main_model:
        return {step: model for step, model in step_models.items() if model}
    main_bare, main_local = _bare_model_name(main_model), is_local_model_id(main_model)
    return {
        step: model for step, model in step_models.items()
        if model and _bare_model_name(model) != main_bare and is_local_model_id(model) == main_local
    }


def _step_override(overrides, step_name: str) -> Optional[str]:
    """Per-step model from a {step_key or step_label: model} mapping."""
    if not isinstance(overrides, dict):
        return None
    label_by_key = {step["key"]: step["label"] for step in PIPELINE_STEPS}
    return overrides.get(step_name) or overrides.get(label_by_key.get(step_name, "")) or None


def get_model_for_step(step_name: str, requested_main_model: Optional[str] = None, user_id: int = 1) -> Optional[str]:
    """Model to run one pipeline step with.

    The model selected in the chat bar (`requested_main_model`) is what the
    user asked for, so it always wins - with one refinement: when it IS the
    user's saved LLM Mapping main model, that mapping's per-step models
    apply, but only those of the same kind (see same_kind_step_models):
    with GPT selected no step runs on Llama, even if an older setting or
    the former Balanced (Hybrid) preset saved Llama for it. The global default (seeded as Llama) is only a fallback for a
    request that names no model at all; it used to override the selection
    for every user without a saved LLM Mapping, so picking GPT still ran
    every SQL step on Llama.
    """
    requested = str(requested_main_model or "").strip()
    user_pipeline = UserModelPipeline.query.filter_by(user_id=user_id).first()

    if user_pipeline and user_pipeline.main_model and (
        not requested or _bare_model_name(requested) == _bare_model_name(user_pipeline.main_model)
    ):
        main_model = requested or user_pipeline.main_model
        overrides = same_kind_step_models(user_pipeline.step_models, main_model)
        return _runtime_model_name(_step_override(overrides, step_name) or main_model)

    if requested:
        return _runtime_model_name(requested)

    config = get_global_default_config(user_id=user_id)
    if not config:
        return None
    settings = config.settings if isinstance(config.settings, dict) else {}
    overrides = same_kind_step_models(settings.get("step_overrides"), config.model)
    return _runtime_model_name(_step_override(overrides, step_name) or config.model)


def get_recommended_preset_payload(preset_key: str, user_id: int = 1, company_code: Optional[str] = None) -> Dict[str, object]:
    available = get_available_models(user_id=user_id, company_code=company_code)
    if not available:
        return {
            "key": preset_key,
            "label": RECOMMENDED_PRESET_DEFINITIONS.get(preset_key, {}).get("label", preset_key),
            "main_model": "",
            "provider": "",
            "step_overrides": {},
            "configured": False,
            "message": "No configured models found. Add models first using existing model configuration flow.",
        }

    definition = RECOMMENDED_PRESET_DEFINITIONS.get(preset_key)
    if not definition:
        return {
            "key": preset_key,
            "label": preset_key,
            "main_model": "",
            "provider": "",
            "step_overrides": {},
            "configured": False,
            "message": "Unknown preset key",
        }

    selector = definition["selector"]
    if selector == "open_source":
        candidates = [m for m in available if _is_open_source_model(m["model"], m["provider"])]
    else:
        candidates = [m for m in available if _is_paid_api_model(m["model"], m["provider"])]

    if not candidates:
        return {
            "key": preset_key,
            "label": definition["label"],
            "main_model": "",
            "provider": "",
            "step_overrides": {},
            "configured": False,
            "message": "No matching models are currently configured for this preset.",
        }

    primary = candidates[0]
    main_model = primary["model"]
    provider = primary["provider"]

    step_overrides = {step["key"]: main_model for step in PIPELINE_STEPS}

    return {
        "key": preset_key,
        "label": definition["label"],
        "main_model": main_model,
        "provider": provider,
        "step_overrides": step_overrides,
        "configured": True,
        "message": "Preset resolved from currently configured models.",
    }


def _user_company_code(user_id: int) -> str:
    try:
        from app.models.user import User
        user = User.query.get(user_id)
        return str(getattr(user, "company_code", "") or "").strip()
    except Exception:
        return ""


def get_step_credentials(step_model: Optional[str], requested_model: Optional[str],
                         requested_key: str = "", user_id: int = 1) -> str:
    """API key for the model one pipeline step runs on.

    The chat request carries the key of the model selected in the chat bar
    only. Every agent used to receive that key, whatever model it ran. With
    Llama selected (no key) and a step set to GPT in LLM Mapping, the GPT
    step got an empty key and failed. With GPT selected and a step set to
    Claude, the OpenAI key was sent to Anthropic.

    Returns requested_key when the step runs the chat-bar model, "" for a
    local model, otherwise the custom_key saved on that model's own
    configuration: the user's own row first, then one saved by the user's
    company. Never another company's key.
    """
    step = str(step_model or "").strip()
    if not step or _bare_model_name(step).lower() == _bare_model_name(requested_model).lower():
        return requested_key or ""
    if step.startswith("ollama://"):
        return ""

    bare = _bare_model_name(step)
    variants = {step, bare, f"api://{bare}"}
    rows = [
        row for row in ModelConfiguration.query.filter(ModelConfiguration.model.in_(variants)).all()
        if row.name != "global_default"
    ]
    company = _user_company_code(user_id)
    own = [row for row in rows if row.user_id == user_id]
    same_company = [
        row for row in rows
        if company and (str(row.company_code or "").strip() == company or _row_company_code(row) == company)
    ]
    for row in own + same_company:
        settings = row.settings if isinstance(row.settings, dict) else {}
        if settings.get("custom_key"):
            return decrypt(settings["custom_key"])
    return ""
