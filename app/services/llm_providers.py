"""Shared resolver for the `api://<provider>/<model>` dynamic LLM syntax.

This block (match on "claude"/"gemini"/"deepseek"/else-openai in the model
id, build the matching LangChain chat model) was copy-pasted independently
across llm_service.py, spreadsheet_query_service.py, and every agent under
databridge_services/agents/. Centralizing it here removes that duplication
without changing any call site's behavior - each caller keeps its own
temperature, key-fallback, and unrecognized-provider handling by passing
those in explicitly.
"""
import os
from typing import Literal, Optional

DEFAULT_OLLAMA_HOST = "http://ollama:11434"

# Path suffixes a stored Ollama endpoint may end with. A model configuration
# can hold the host root, the OpenAI-compatible /v1 path, /api/chat or
# /api/generate - and different callers need different endpoints.
_OLLAMA_PATH_SUFFIXES = ("/api/chat", "/api/generate", "/api", "/v1")


def resolve_ollama_endpoint(base_url: Optional[str],
                            endpoint: Literal["chat", "generate"],
                            default_host: str = DEFAULT_OLLAMA_HOST) -> str:
    """Returns the Ollama URL for `endpoint` ("chat" for a messages
    payload, "generate" for a prompt payload), whatever form the configured
    base_url was saved in. Falls back to default_host when none is set."""
    url = str(base_url or "").strip().rstrip("/")
    for suffix in _OLLAMA_PATH_SUFFIXES:
        if url.endswith(suffix):
            url = url[: -len(suffix)]
            break
    return f"{url or default_host.rstrip('/')}/api/{endpoint}"

# Bare provider-family names a user can type into "Configure New Model" that
# will always 404 against the provider's API (e.g. "gpt" instead of
# "gpt-4o") - resolve_dynamic_llm's substring match ("gpt" in actual_model)
# lets these through, so they must be rejected before they're ever saved.
_BARE_PROVIDER_NAMES = {"gpt", "openai", "claude", "anthropic", "gemini", "google", "deepseek"}


def validate_dynamic_model_id(model_id: str) -> Optional[str]:
    """Returns an error message if `model_id` (the part after the
    "api://" prefix, as passed to resolve_dynamic_llm) is a bare
    provider-family name rather than an actual deployable model id -
    None if it looks usable."""
    bare = (model_id or "").strip().lower()
    if bare in _BARE_PROVIDER_NAMES:
        return (
            f"'{model_id}' is a provider family name, not a specific model. "
            "Enter the exact model id your API key can call, e.g. "
            "'claude-3-5-sonnet', 'gemini-1.5-pro', or 'deepseek-chat'."
        )
    return None


def resolve_dynamic_llm(actual_model: str, custom_key: str, temperature: float = 0,
                         openai_fallback_key: str = None, strict: bool = True):
    """Builds a LangChain chat model for an `api://` model id with the
    prefix already stripped and lowercased by the caller.

    strict=True raises ValueError for a model id matching none of the known
    provider keywords (claude/gemini/deepseek/gpt/openai) - this is what
    every call site except spreadsheet_query_service does today.
    strict=False instead falls back to ChatOpenAI(model=actual_model, ...),
    matching spreadsheet_query_service._invoke_llm's existing behavior.
    """
    if "claude" in actual_model:
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(
            model=actual_model,
            temperature=temperature,
            anthropic_api_key=custom_key if custom_key else os.getenv("ANTHROPIC_API_KEY"),
        )

    if "gemini" in actual_model:
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=actual_model,
            temperature=temperature,
            google_api_key=custom_key if custom_key else os.getenv("GOOGLE_API_KEY"),
        )

    if "deepseek" in actual_model:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(
            model=actual_model,
            temperature=temperature,
            openai_api_key=custom_key if custom_key else os.getenv("DEEPSEEK_API_KEY"),
            openai_api_base="https://api.deepseek.com/v1",
        )

    if strict:
        if "gpt" in actual_model or "openai" in actual_model:
            from app.services.openai_models import openai_chat_model
            return openai_chat_model(
                actual_model,
                temperature=temperature,
                api_key=custom_key if custom_key else openai_fallback_key,
            )
        raise ValueError(
            f"Custom cloud provider mapping failed: Identifier '{actual_model}' "
            f"does not match any recognized provider keyword (claude, gemini, deepseek, gpt)."
        )

    from app.services.openai_models import openai_chat_model
    return openai_chat_model(
        actual_model,
        temperature=temperature,
        api_key=custom_key if custom_key else openai_fallback_key,
    )
