"""
Fallback from a failing local (Ollama) model to a cloud model.

When a Llama/Ollama call fails - connection refused, timeout, HTTP error
(e.g. a 500 while the model is still loading or out of memory) or an empty
reply - the same prompt is sent to a cloud model instead of letting the
step quietly degrade into a weak backup plan. Every fallback is:

  * printed to the server log,
  * recorded in the LLM Calls report (the failed Ollama call, status
    "error", and the cloud call that replaced it), and
  * shown in the Chain of Thought as a "Model Fallback" step.

Which cloud model takes over:
  1. the model selected in the chat bar, when it is a cloud (api://) model;
  2. otherwise (the chat bar itself is on Llama) the user's first configured
     cloud model, with that model's own saved key;
  Only models on the organisation's approved list are considered, and with
  Model Routing on its own "If the model fails" setting decides instead.
  3. if the user has no cloud model configured, nothing takes over: the
     failure is logged and re-raised, exactly as before.

The chat-bar model and key are per request. `request_context()` sets them
at the request entry point (RouterService.get_smart_response); worker
threads inherit them through contextvars.copy_context (see
router_service's ThreadPoolExecutor).
"""
from __future__ import annotations

import os
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Optional, Tuple

from app.services.llm_call_logger import record_llm_call, tracked_invoke
from app.services.model_routing_runtime import is_model_allowed, note_failure, routing_decides
from app.services.model_routing_service import RoutingError

FALLBACK_STEP_TITLE = "Model Fallback"

_request_ctx: ContextVar[Optional[dict]] = ContextVar("ollama_fallback_request", default=None)


@contextmanager
def request_context(model_name: str, custom_key: str = "", user_id=None, session_id=None):
    """Make the chat-bar model and key available to every Ollama call made
    while handling this request (including in threads started with a copied
    context)."""
    token = _request_ctx.set({
        "model_name": str(model_name or ""),
        "custom_key": custom_key or "",
        "user_id": user_id,
        "session_id": session_id,
    })
    try:
        yield
    finally:
        _request_ctx.reset(token)


def _is_cloud_model(model_name: str) -> bool:
    value = str(model_name or "").strip()
    if value.startswith("api://"):
        return True
    if value.startswith("ollama://") or not value or value == "llama3":
        return False
    from app.services.model_registry_service import MODELS_REGISTRY
    from app.services.openai_models import is_openai_model_name
    return (MODELS_REGISTRY.get(value) or {}).get("type") == "api" or is_openai_model_name(value)


def _first_configured_cloud_model(ctx: dict) -> Optional[Tuple[str, str]]:
    """(model, key) of the user's first configured api:// model - their own
    configuration first, then one saved by their company."""
    from app.models.model_config import ModelConfiguration
    from app.services.model_selection_service import get_step_credentials

    user_id = ctx.get("user_id") or 1
    rows = [
        row for row in ModelConfiguration.query.filter(ModelConfiguration.model.like("api://%"))
        .order_by(ModelConfiguration.id).all()
        if row.name != "global_default"
    ]
    rows.sort(key=lambda row: 0 if row.user_id == user_id else 1)
    for row in rows:
        key = get_step_credentials(row.model, ctx.get("model_name"), ctx.get("custom_key"), user_id=user_id)
        if (key or row.user_id == user_id) and is_model_allowed(row.model, user_id):
            return row.model, key
    return None


def resolve_fallback_model() -> Optional[Tuple[str, str]]:
    """(cloud model id, api key) to fall back to for the current request, or
    None when there is no request context or no cloud model available."""
    ctx = _request_ctx.get()
    if not ctx:
        return None
    if "fallback" not in ctx:  # resolved once per request
        model = ctx.get("model_name")
        if _is_cloud_model(model):
            model = model if model.startswith("api://") else f"api://{model}"
            ctx["fallback"] = (model, ctx.get("custom_key", "")) if is_model_allowed(model, ctx.get("user_id")) else None
        else:
            try:
                ctx["fallback"] = _first_configured_cloud_model(ctx)
            except Exception as e:  # no app context / DB unavailable
                print(f"⚠️ [OllamaFallback] Could not look up a configured cloud model: {e}")
                ctx["fallback"] = None
    return ctx["fallback"]


def _display_name(model_name: str) -> str:
    bare = str(model_name or "").split("://", 1)[-1]
    from app.services.model_registry_service import MODELS_REGISTRY
    return (MODELS_REGISTRY.get(bare) or {}).get("display_name") or bare


def _note_fallback(local_model: str, cloud_model: str, purpose: str) -> None:
    ctx = _request_ctx.get() or {}
    session_id = ctx.get("session_id")
    if session_id is None:
        return
    from app.services.stream_manager import stream_manager
    stream_manager.push_step(
        session_id,
        f"{FALLBACK_STEP_TITLE} - {_display_name(local_model)} was unavailable, "
        f"so this step used {_display_name(cloud_model)} instead.",
        is_sql=False,
    )


def take_over(error: Exception, *, purpose: str, local_model: str) -> Tuple[str, str]:
    """A local model call failed with `error`: log it, record it in LLM
    Calls, note it in the Chain of Thought and return the (cloud model id,
    api key) to use instead. Re-raises `error` when no cloud model is
    available.

    For call sites that can't simply resend a prompt - e.g. tool calling,
    which needs the cloud model's own tool-binding path."""
    if isinstance(error, RoutingError):
        raise error          # not approved: never answer with a different model
    ctx = _request_ctx.get() or {}
    local = str(local_model or "").split("://", 1)[-1] or "local model"
    print(f"⚠️ [OllamaFallback] {purpose}: local model '{local}' failed - {error}")
    record_llm_call(
        purpose=purpose, model_name=local, provider="ollama", status="error",
        error_message=str(error)[:500], user_id=ctx.get("user_id"), session_id=ctx.get("session_id"),
    )

    if routing_decides():
        note_failure(purpose, f"ollama://{local}", error)
        raise error
    target = resolve_fallback_model()
    if not target:
        print(f"⚠️ [OllamaFallback] {purpose}: no cloud model configured to fall back to - keeping the failure")
        raise error

    cloud_model, cloud_key = target
    print(f"🔁 [OllamaFallback] {purpose}: routing to cloud model '{cloud_model.split('://', 1)[-1]}' instead")
    _note_fallback(local, cloud_model, purpose)
    return cloud_model, cloud_key


def run_with_fallback(
    ollama_call: Callable[[], str],
    prompt,
    *,
    purpose: str,
    local_model: str,
    temperature: float = 0.0,
) -> str:
    """Run `ollama_call` (returns the model's text). If it raises or returns
    nothing, log it and send `prompt` (a string or LangChain messages) to
    the fallback cloud model instead, returning that model's text.

    Re-raises the original error when no cloud model is available, so
    callers keep their existing error handling."""
    ctx = _request_ctx.get() or {}
    try:
        text = ollama_call()
        if isinstance(text, str) and text.strip():
            return text
        error: Exception = RuntimeError("Ollama returned an empty response")
    except Exception as e:
        error = e

    cloud_model, cloud_key = take_over(error, purpose=purpose, local_model=local_model)
    bare = cloud_model.split("://", 1)[-1].lower()

    from app.services.llm_providers import resolve_dynamic_llm
    llm = resolve_dynamic_llm(
        bare, cloud_key, temperature=temperature,
        openai_fallback_key=os.getenv("OPENAI_API_KEY"), strict=False,
    )
    start = time.monotonic()
    response = tracked_invoke(
        llm, prompt, purpose=f"{purpose}.fallback", model_name=bare,
        user_id=ctx.get("user_id"), session_id=ctx.get("session_id"),
    )
    print(f"✅ [OllamaFallback] {purpose}: answered by '{bare}' in {int((time.monotonic() - start) * 1000)}ms")
    return (response.content or "").strip()
