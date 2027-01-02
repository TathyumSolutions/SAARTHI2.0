"""Applies Model Routing to live LLM calls.

Every LLM call in the app goes through one of two doors, and both check the
approved-model list immediately before anything is sent:

  * llm_call_logger.tracked_invoke()  - cloud models (LangChain clients)
  * ollama_post() below               - local models (Ollama's HTTP API)

Both also apply the guardrails' PII protection (guardrails/context.py):
cloud models get tokens, local models get the real values.

If a routed step's model fails for a temporary reason (timeout, rate limit,
outage, retired model) and the admin allowed a backup, the backup is tried
once, here. With routing on, the admin's choice replaces the automatic
local-to-cloud fallback (ollama_fallback.py).
"""
from __future__ import annotations

import functools
import inspect
import json
import re
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Optional

import requests
from flask import has_app_context, has_request_context

from app.services import model_routing_service as routing
from app.services.guardrails.context import protect_messages, restore_prompt, restore_response
from app.services.model_routing_service import Route, RoutingError, display_name, model_key

OLLAMA_BACKUP_TIMEOUT = 300

# If one of these fails, the answer is still correct without it - it only
# loses some polish. Any other blocked or failed call stops the answer.
OPTIONAL_PURPOSES = {
    'query_simplifier.simplify', 'sql_generator.narration', 'query_formatter.insights',
    'data_insight.generate', 'rag.intent_analysis', 'rag.analysis', 'rag.hyde', 'rag.multi_query',
    'router.result_combiner', 'router.follow_up_rewrite',
}


class ModelNotApprovedError(RoutingError):
    pass


@dataclass
class RequestState:
    user_id: Optional[int] = None
    company_code: Optional[str] = None
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    org_key: Optional[str] = None
    test_step: Optional[str] = None       # accuracy test: run this step...
    test_model: Optional[str] = None      # ...on this model, everything else unchanged
    step_ms: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)   # [(purpose, message)]


@dataclass
class ActiveStep:
    step: str
    route: Optional[Route] = None
    served_by: Optional[str] = None       # backup that answered the last Ollama call


_state: ContextVar[Optional[RequestState]] = ContextVar('model_routing_state', default=None)
_active: ContextVar[Optional[ActiveStep]] = ContextVar('model_routing_step', default=None)


# ---------------------------------------------------------------- identity

@contextmanager
def request_scope(user_id, company_code=None, **test):
    state = RequestState(user_id=user_id, company_code=company_code, **test)
    state_token, active_token = _state.set(state), _active.set(None)
    try:
        yield state
    finally:
        _state.reset(state_token)
        _active.reset(active_token)


def current_state() -> Optional[RequestState]:
    return _state.get()


def is_test_run() -> bool:
    state = _state.get()
    return bool(state and state.test_step)


def current_user_id(explicit=None):
    if explicit is not None:
        return explicit
    state = _state.get()
    if state and state.user_id is not None:
        return state.user_id
    if has_request_context():
        try:
            from flask_jwt_extended import get_jwt_identity
            identity = get_jwt_identity()
            return int(identity) if identity is not None else None
        except Exception:
            return None
    return None


def _org(user_id) -> str:
    state = _state.get()
    if state and state.user_id == user_id:
        if state.org_key is None:
            state.org_key = routing.org_key_for(user_id)
        return state.org_key
    return routing.org_key_for(user_id)


# ---------------------------------------------------------------- approval

def _is_optional(purpose: str) -> bool:
    return purpose.removesuffix('.fallback') in OPTIONAL_PURPOSES


def _problem(purpose: str, message: str) -> None:
    state = _state.get()
    if state:
        state.problems.append((purpose, message))


def is_model_allowed(model, user_id=None) -> bool:
    if not has_app_context():
        return True      # no database, so no organisation (unit tests, scripts)
    uid = current_user_id(user_id)
    if uid is None:
        return not has_request_context()
    return routing.is_approved(_org(uid), model)


def ensure_allowed(model, *, purpose: str, user_id=None) -> None:
    """Raises ModelNotApprovedError unless this organisation approved the
    model. Never swaps in a different model."""
    if is_model_allowed(model, user_id):
        state, active = _state.get(), _active.get()
        if state and active and state.test_step == active.step and model_key(model) == model_key(state.test_model):
            state.step_ms.setdefault(active.step, 0)    # the tested model really ran
        return
    message = (f"The model {display_name(model)} is not approved for your organisation, so nothing was sent to it. "
               "Choose an approved model, or ask your administrator to approve it in Model Routing.")
    print(f"⛔ [ModelRouting] Blocked {model} for {purpose}")
    _problem(purpose, message)
    raise ModelNotApprovedError(message)


# ------------------------------------------------------------------- steps

def activate_step(step: str, user_id=None) -> Optional[Route]:
    """Marks `step` as running and returns its route. None means routing is
    off (or has no say here): use the existing model selection."""
    if _state.get() is not None:     # outside a question there is nothing to reset it
        _active.set(ActiveStep(step))
    if not has_app_context():
        return None
    uid = current_user_id(user_id)
    if uid is None:
        return None
    state = _state.get()
    try:
        if state and state.test_step == step:
            route = Route(step, state.test_model, None, 'test', None, 'accuracy test')
        else:
            route = routing.resolve_route(_org(uid), step)
            if route and state and state.test_step:
                route.backup = None      # a test must measure the model it names
    except RoutingError as exc:
        _problem(f'step.{step}', str(exc))
        raise
    if state:
        _active.set(ActiveStep(step, route))
    if route:
        print(f"[ModelRouting] {step} -> {route.model} ({route.method}: {route.reason})")
    return route


def route_context(step: str, ctx: dict) -> dict:
    """ctx for one answer track, with the routed model and its own key."""
    route = activate_step(step, ctx.get('user_id'))
    if not route:
        return ctx
    if model_key(route.model) == model_key(ctx.get('model_name')):
        return {**ctx, 'model_name': route.model}
    key, _ = routing.model_credentials(_org(current_user_id(ctx.get('user_id'))), route.model, ctx.get('user_id'))
    return {**ctx, 'model_name': route.model, 'custom_key': key}


def saved_credentials(model, user_id=None):
    """(api_key, base_url) the current user may use for a model."""
    uid = current_user_id(user_id)
    if not has_app_context() or uid is None:
        return '', ''
    from app.services.model_config_access_service import saved_model_credentials
    return saved_model_credentials(model, uid)


def routing_decides() -> bool:
    """True while a step runs on a model chosen by Model Routing."""
    active = _active.get()
    return bool(active and active.route)


def _route_for(model) -> Optional[Route]:
    """The active route, if this call is on the model it chose. Helper calls
    a step makes on some other model are not the route's to retry."""
    active = _active.get()
    if active and active.route and model_key(active.route.model) == model_key(model):
        return active.route
    return None


def raise_if_stopped(step: str) -> None:
    """Ends the pipeline when an essential call was blocked or failed, in
    place of the agents' own retry loop repeating the same failure."""
    state = _state.get()
    if not state:
        return
    for purpose, message in state.problems:
        if not _is_optional(purpose) and purpose.split('.')[0] in (step, 'step'):
            raise RoutingError(message)


# ----------------------------------------------------------------- backups

def is_temporary_failure(exc) -> bool:
    """True for a timeout, rate limit, outage or retired model. False for a
    bad key or bad request, which a different model would only hide."""
    status = (getattr(exc, 'status_code', None)
              or getattr(getattr(exc, 'response', None), 'status_code', None)
              or getattr(exc, 'code', None))
    if isinstance(status, int):
        if status in (404, 408, 410, 429) or status >= 500:
            return True
        return status == 400 and bool(re.search(r'deprecat|decommission|retired|model_not_found', str(exc), re.I))
    if isinstance(exc, (requests.Timeout, requests.ConnectionError, TimeoutError, ConnectionError)):
        return True
    return bool(re.search(r'Timeout|Connection|RateLimit|ServiceUnavailable|InternalServer|ResourceExhausted|NotFound',
                          type(exc).__name__))


def note_failure(purpose: str, model, exc) -> None:
    if _route_for(model):
        _problem(purpose, f"The model {display_name(model)} is unavailable right now, so this question could not be "
                          "answered. Please try again shortly, or ask your administrator to check Model Routing.")


def backup_for(model, exc, needs_tools=False) -> Optional[str]:
    route = _route_for(model)
    if not route or not route.backup or not is_temporary_failure(exc):
        return None
    if needs_tools:
        approved = routing.approved_models(_org(current_user_id())).get(model_key(route.backup))
        if not approved or not approved.supports_tools or routing.is_local(route.backup):
            return None
    return route.backup


def build_chat_model(model, api_key: str, base_url: str, temperature: float = 0.0):
    """LangChain client for an api:// model."""
    name = display_name(model).lower()
    if base_url:
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=name, temperature=temperature,
                          openai_api_key=api_key or 'placeholder-key', openai_api_base=base_url)
    import os
    from app.services.llm_providers import resolve_dynamic_llm
    return resolve_dynamic_llm(name, api_key, temperature=temperature,
                               openai_fallback_key=os.getenv('OPENAI_API_KEY'), strict=False)


def call_backup(backup: str, messages, *, purpose: str, tools=None, temperature=0.0, user_id=None):
    """Runs one request on the backup model and returns a LangChain message,
    with PII tokens still in place: the caller logs it, then restores them."""
    ensure_allowed(backup, purpose=purpose, user_id=user_id)
    local = routing.is_local(backup)
    messages = restore_prompt(messages) if local else protect_messages(messages, 'api')
    uid = current_user_id(user_id)
    api_key, base_url = routing.model_credentials(_org(uid), backup, uid)
    print(f"↪️ [ModelRouting] {purpose}: using backup {backup}")
    if not local:
        llm = build_chat_model(backup, api_key, base_url, temperature)
        return (llm.bind_tools(tools) if tools else llm).invoke(messages)

    from langchain_core.messages import AIMessage
    from app.services.llm_call_logger import _messages_to_text
    from app.services.llm_providers import resolve_ollama_endpoint
    prompt = messages if isinstance(messages, str) else "\n\n".join(
        str(getattr(m, 'content', m)) for m in messages) if isinstance(messages, list) else _messages_to_text(messages)
    response = requests.post(
        resolve_ollama_endpoint(base_url, 'generate'),
        json={'model': display_name(backup), 'prompt': prompt, 'stream': False,
              'options': {'temperature': temperature}},
        timeout=OLLAMA_BACKUP_TIMEOUT,
    )
    response.raise_for_status()
    body = response.json()
    used_in, used_out = body.get('prompt_eval_count') or 0, body.get('eval_count') or 0
    return AIMessage(content=str(body.get('response') or '').strip(), usage_metadata={
        'input_tokens': used_in, 'output_tokens': used_out, 'total_tokens': used_in + used_out})


class _BackupResponse:
    """A backup's answer in the shape callers expect from Ollama."""
    status_code = 200

    def __init__(self, message):
        usage = getattr(message, 'usage_metadata', None) or {}
        content = message.content if isinstance(message.content, str) else json.dumps(message.content)
        self._body = {
            'response': content, 'done': True,
            'message': {'role': 'assistant', 'content': content, 'tool_calls': [
                {'function': {'name': c['name'], 'arguments': c.get('args') or {}}}
                for c in (getattr(message, 'tool_calls', None) or [])]},
            'prompt_eval_count': usage.get('input_tokens'), 'eval_count': usage.get('output_tokens'),
        }

    def json(self):
        return self._body

    @property
    def text(self):
        return json.dumps(self._body)

    def raise_for_status(self):
        return None


def ollama_post(url, *, json, timeout, purpose: str, user_id=None):
    """requests.post for Ollama, with the approval check before it and the
    step's backup after it. The caller handles the response as before."""
    payload, model = json, f"ollama://{json['model']}"
    ensure_allowed(model, purpose=purpose, user_id=user_id)
    active = _active.get()
    if active:
        active.served_by = None

    started = time.monotonic()
    # Runs on the customer's own server, so it gets the real values.
    sent = dict(payload)
    if isinstance(sent.get('prompt'), str):
        sent['prompt'] = restore_prompt(sent['prompt'])
    if sent.get('messages'):
        sent['messages'] = [{**m, 'content': restore_prompt(m.get('content') or '')}
                            for m in sent['messages']]
    try:
        response = requests.post(url, json=sent, timeout=timeout)
        status = getattr(response, 'status_code', 200)
        # Other error statuses go back to the caller, which has its own handling.
        if not isinstance(status, int) or not (status in (404, 408, 410, 429) or status >= 500):
            return response
        response.raise_for_status()
        return response
    except Exception as exc:
        backup = backup_for(model, exc, needs_tools=bool(payload.get('tools')))
        from app.services.llm_call_logger import record_llm_call
        if _route_for(model):
            record_llm_call(purpose=purpose, model_name=payload['model'], provider='ollama', user_id=user_id,
                            duration_ms=int((time.monotonic() - started) * 1000),
                            status='error', error_message=str(exc))
        if not backup:
            note_failure(purpose, model, exc)
            raise
        if payload.get('messages'):
            from langchain_core.messages import HumanMessage, SystemMessage
            messages = [(SystemMessage if m['role'] == 'system' else HumanMessage)(content=m['content'])
                        for m in payload['messages']]
        else:
            messages = payload['prompt']
        try:
            message = call_backup(backup, messages, purpose=purpose, tools=payload.get('tools'), user_id=user_id)
        except Exception as backup_exc:
            note_failure(purpose, model, backup_exc)
            raise
        active.served_by = backup    # the caller's own log entry is credited to it
        return _BackupResponse(restore_response(message, purpose))


# ----------------------------------------------------------------- logging

def log_fields(model_name, provider, duration_ms, is_backup=False) -> dict:
    """Routing columns for one LLMCallLog row; may correct model/provider
    when a backup answered."""
    state, active = _state.get(), _active.get()
    fields = {'routing_backup_used': bool(is_backup)}
    if state:
        fields['request_id'] = state.request_id
    if not active:
        return fields
    if active.served_by:
        backup, active.served_by = active.served_by, None
        fields.update(model=display_name(backup), routing_backup_used=True,
                      provider='ollama' if routing.is_local(backup) else 'api')
    called = f"{'ollama' if provider == 'ollama' else 'api'}://{model_name}"
    if state and duration_ms and (not state.test_step or model_key(called) == model_key(state.test_model)):
        state.step_ms[active.step] = state.step_ms.get(active.step, 0) + duration_ms
    route = active.route
    if route and (fields['routing_backup_used'] or _route_for(called)):
        fields.update(routing_step=route.step, routing_method=route.method,
                      routing_priority=route.priority, routing_reason=route.reason[:255])
    return fields


# ------------------------------------------------------- one user question

def _finalise(state: RequestState, result):
    """Shows the user why a question stopped, in place of the agents'
    generic error text."""
    if not state.problems or not isinstance(result, dict):
        return result
    essential = list(dict.fromkeys(m for p, m in state.problems if not _is_optional(p)))
    optional = list(dict.fromkeys(m for p, m in state.problems if _is_optional(p)))
    if optional:
        result['steps'] = list(result.get('steps') or []) + [f"Skipped an optional step - {m}" for m in optional]
    if essential:
        message = ' '.join(essential)
        if result.get('router_decision') == 'MULTI' and (result.get('table') or result.get('query_code')):
            result['answer'] = f"{result.get('answer') or ''}\n\n(Note: this answer may be incomplete. {message})".strip()
        else:
            result.update(answer=message, error=True, sql=None, table=[], chart={}, insights=[], format='text')
    return result


def routed_request(func):
    """Decorator for RouterService.get_smart_response: gives the question
    its own routing scope, unless a test run already opened one."""
    signature = inspect.signature(func)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        bound.apply_defaults()
        if _state.get():
            return _finalise(_state.get(), func(*args, **kwargs))
        with request_scope(bound.arguments['user_id'], bound.arguments['company_code']) as state:
            return _finalise(state, func(*args, **kwargs))
    return wrapper
