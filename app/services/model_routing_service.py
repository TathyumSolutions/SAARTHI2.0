"""Model Routing: which model runs each step, and which models an
organisation's data may be sent to at all.

This module holds the settings and the decision. Applying the decision to
live LLM calls (approval check, backup, logging) is model_routing_runtime.py.
"""
from __future__ import annotations

import math
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.llm_call_log import LLMCallLog
from app.models.model_config import ModelConfiguration
from app.models.model_routing import (
    ApprovedModel, ModelRoutingSettings, RoutingTestCase, RoutingTestResult,
)
from app.models.user import User
from app.models.user_model_pipeline import UserModelPipeline
from app.services.model_registry_service import MODELS_REGISTRY
from app.services.openai_models import is_openai_configured, is_openai_model_name, openai_mini_model, openai_model
from app.utils.crypto import decrypt

METHODS = ('fixed', 'automatic')
PRIORITIES = ('accuracy', 'cost', 'latency', 'balanced')
FAILURE_MODES = ('stop', 'backup')

# Only steps that really call an LLM. Query Validator, Data Visualizer and
# Error Diagnosis are plain code, so there is no model to route for them.
STEPS = [
    {'key': 'router', 'label': 'Question Routing', 'purposes': ('router.',), 'tools': True, 'min': 90},
    {'key': 'query_simplifier', 'label': 'Query Simplifier', 'purposes': ('query_simplifier.',), 'tools': False, 'min': 90},
    {'key': 'query_sense', 'label': 'Query Sense', 'purposes': ('query_sense.',), 'tools': False, 'min': 90},
    {'key': 'sql_generator', 'label': 'SQL Generator', 'purposes': ('sql_generator.',), 'tools': False, 'min': 95},
    {'key': 'query_formatter', 'label': 'Query Formatter', 'purposes': ('query_formatter.',), 'tools': False, 'min': 90},
    {'key': 'data_insight_generator', 'label': 'Data Insight Generator', 'purposes': ('data_insight.',), 'tools': False, 'min': 90},
    {'key': 'document_answer', 'label': 'Document Answers', 'purposes': ('rag.answer',), 'tools': False, 'min': 90},
    {'key': 'spreadsheet_query', 'label': 'Spreadsheet Queries', 'purposes': ('spreadsheet.',), 'tools': False, 'min': 90},
    {'key': 'api_tools', 'label': 'API Tools', 'purposes': ('api_tool.',), 'tools': True, 'min': 90},
    {'key': 'general_answer', 'label': 'General Answers', 'purposes': ('general.',), 'tools': False, 'min': 90},
]
STEP_BY_KEY = {s['key']: s for s in STEPS}

OVERRIDE_FIELDS = ('method', 'priority', 'on_failure', 'primary_model', 'backup_model')
MIN_TEST_CASES = 10           # fewer results than this say too little to rank on
MIN_LATENCY_CALLS = 5
METRICS_MAX_AGE = timedelta(hours=24)
METRICS_WINDOW = timedelta(days=7)
DEFAULT_TOKENS = (2000, 300)  # per call, until a step has logged usage


class RoutingError(Exception):
    """Carries a message that is safe and useful to show to the user."""


class RoutingValidationError(ValueError):
    pass


@dataclass
class Route:
    step: str
    model: str
    backup: Optional[str]
    method: str
    priority: Optional[str]
    reason: str
    warning: str = ''


# ------------------------------------------------------------------ names

def is_local(model) -> bool:
    value = str(model or '').strip()
    if value.startswith('api://'):
        return False
    return (value.startswith('ollama://') or value == 'llama3'
            or MODELS_REGISTRY.get(value, {}).get('type') == 'open_source')


def runtime_name(model) -> str:
    """The prefixed id every answer track accepts."""
    value = str(model or '').strip()
    if not value or value.startswith(('ollama://', 'api://')):
        return value
    return f"ollama://{value}" if is_local(value) else f"api://{value}"


def model_key(model) -> str:
    """Canonical id for comparisons. Keeps the api/ollama prefix on purpose:
    a model on your own server and the same model at a cloud vendor are
    different places for data to go."""
    prefix, _, name = runtime_name(model).partition('://')
    name = name.lower()
    if prefix == 'ollama' and name.endswith(':latest'):
        name = name[:-len(':latest')]
    return f"{prefix}://{name}" if name else ''


def display_name(model) -> str:
    return str(model or '').split('://', 1)[-1]


# ----------------------------------------------------------- organisation

def org_key_for(user_id) -> str:
    user = db.session.get(User, int(user_id)) if user_id is not None else None
    company = str(getattr(user, 'company_code', '') or '').strip()
    return f"company:{company}" if company else f"user:{user_id}"


def _org_user_ids(org_key: str) -> List[int]:
    kind, _, value = org_key.partition(':')
    if kind == 'user':
        return [int(value)]
    return [row.id for row in User.query.filter_by(company_code=value).all()]


def org_configurations(org_key: str) -> List[ModelConfiguration]:
    """This organisation's own model configurations - never another's."""
    ids = _org_user_ids(org_key)
    kind, _, value = org_key.partition(':')
    condition = ModelConfiguration.user_id.in_(ids)
    if kind == 'company':
        condition = condition | (ModelConfiguration.company_code == value)
    return ModelConfiguration.query.filter(condition).order_by(ModelConfiguration.id).all()


def model_credentials(org_key: str, model, user_id=None):
    """(api_key, base_url) for a model an admin chose in Model Routing, from
    any of the organisation's configurations of it - choosing it for everyone
    is the admin's permission to use its key. Every other lookup is stricter:
    model_config_access_service.saved_model_credentials()."""
    wanted = model_key(model)
    rows = [r for r in org_configurations(org_key)
            if r.name != 'global_default' and model_key(r.model) == wanted]
    rows.sort(key=lambda r: r.user_id != user_id)
    key = base_url = ''
    for row in rows:
        settings = row.settings if isinstance(row.settings, dict) else {}
        if settings.get('custom_key') or settings.get('base_url'):
            key, base_url = decrypt(settings.get('custom_key') or ''), settings.get('base_url') or ''
            break
    return key, base_url


def _openai_names(config) -> List[str]:
    """OpenAI models named in rag_config.yaml (vision, transcription, HyDE)."""
    if not isinstance(config, dict):
        return []
    names = [v for k, v in config.items() if k.endswith('model') and isinstance(v, str) and is_openai_model_name(v)]
    return names + [n for v in config.values() for n in _openai_names(v)]


def _models_in_use(org_key: str) -> List[str]:
    """Every model this organisation could be calling today. Used once, to
    fill the approved list so that switching enforcement on breaks nothing."""
    configs = org_configurations(org_key)
    found = ['ollama://llama2:7b']
    for row in configs:
        found.append(row.model)
        settings = row.settings if isinstance(row.settings, dict) else {}
        found.extend((settings.get('step_overrides') or {}).values())
    ids = _org_user_ids(org_key)
    for pipeline in UserModelPipeline.query.filter(UserModelPipeline.user_id.in_(ids)).all():
        found.append(pipeline.main_model)
        found.extend((pipeline.step_models or {}).values())

    env_key = bool((os.getenv('OPENAI_API_KEY') or '').strip())
    if is_openai_configured() and (env_key or any(is_openai_model_name(model_key(r.model)[6:]) for r in configs)):
        # The models from .env that Saarthi picks itself (routing, summaries).
        found += [f"api://{openai_model()}", f"api://{openai_mini_model()}"]
    if env_key:
        from app.services.rag_config import load_rag_config
        found += [f"api://{name}" for name in _openai_names(load_rag_config())]
    return [m for m in found if m and model_key(m)]


def get_settings(org_key: str) -> ModelRoutingSettings:
    """The organisation's settings, created (routing off, today's models
    approved) the first time they are needed."""
    row = ModelRoutingSettings.query.filter_by(org_key=org_key).first()
    if row:
        return row
    row = ModelRoutingSettings(org_key=org_key, enabled=False, min_accuracy={}, step_overrides={})
    db.session.add(row)
    for key, name in {model_key(m): runtime_name(m) for m in _models_in_use(org_key)}.items():
        db.session.add(ApprovedModel(org_key=org_key, model=name, model_key=key,
                                     supports_tools=not is_local(name)))
    try:
        db.session.commit()
    except IntegrityError:   # another worker created them at the same moment
        db.session.rollback()
        row = ModelRoutingSettings.query.filter_by(org_key=org_key).one()
    return row


# --------------------------------------------------------- approved models

def approved_models(org_key: str) -> Dict[str, ApprovedModel]:
    get_settings(org_key)
    return {m.model_key: m for m in
            ApprovedModel.query.filter_by(org_key=org_key).order_by(ApprovedModel.id).all()}


def is_approved(org_key: str, model) -> bool:
    get_settings(org_key)
    return ApprovedModel.query.filter_by(org_key=org_key, model_key=model_key(model)).first() is not None


def invalidate_metrics(org_key: str) -> None:
    row = get_settings(org_key)
    row.metrics_at = None


def approve_model(org_key: str, model, user_id=None) -> ApprovedModel:
    key = model_key(model)
    if not key:
        raise RoutingValidationError('Choose a model to approve.')
    get_settings(org_key)
    row = ApprovedModel.query.filter_by(org_key=org_key, model_key=key).first()
    if not row:
        name = runtime_name(model)
        row = ApprovedModel(org_key=org_key, model=name, model_key=key,
                            supports_tools=not is_local(name), approved_by=user_id)
        db.session.add(row)
        invalidate_metrics(org_key)
        db.session.commit()
    return row


def model_uses(cfg: dict, key: str) -> List[str]:
    """Where the settings name this model as primary or backup."""
    uses = [f"overall {field.split('_')[0]}" for field in ('primary_model', 'backup_model')
            if key == model_key(cfg.get(field))]
    for step, override in (cfg.get('step_overrides') or {}).items():
        uses += [f"{STEP_BY_KEY[step]['label']} {field.split('_')[0]}"
                 for field in ('primary_model', 'backup_model')
                 if key == model_key(override.get(field)) and step in STEP_BY_KEY]
    return uses


# ---------------------------------------------------------------- settings

def to_config(row: ModelRoutingSettings) -> dict:
    return {
        'enabled': bool(row.enabled), 'method': row.method, 'priority': row.priority,
        'on_failure': row.on_failure, 'primary_model': row.primary_model,
        'backup_model': row.backup_model,
        'min_accuracy': dict(row.min_accuracy or {}),
        'step_overrides': dict(row.step_overrides or {}),
    }


def effective(cfg: dict, step: str) -> dict:
    """Overall settings with this step's own overrides on top."""
    merged = {field: cfg.get(field) for field in OVERRIDE_FIELDS}
    merged.update({k: v for k, v in ((cfg.get('step_overrides') or {}).get(step) or {}).items() if v})
    return merged


def clean_config(org_key: str, data: dict) -> dict:
    """Validates settings sent by the page; raises RoutingValidationError."""
    if not isinstance(data, dict):
        raise RoutingValidationError('Settings must be an object.')
    approved = approved_models(org_key)

    def pick(source, field, allowed, where):
        value = source.get(field)
        if value not in allowed:
            raise RoutingValidationError(f"{where}: {field} must be one of {', '.join(allowed)}.")
        return value

    def model(source, field, where):
        value = source.get(field)
        if not value:
            return None
        if model_key(value) not in approved:
            raise RoutingValidationError(f"{where}: {display_name(value)} is not an approved model.")
        return approved[model_key(value)].model

    if not isinstance(data.get('enabled'), bool):
        raise RoutingValidationError('enabled must be true or false.')
    cfg = {
        'enabled': data['enabled'],
        'method': pick(data, 'method', METHODS, 'Overall'),
        'priority': pick(data, 'priority', PRIORITIES, 'Overall'),
        'on_failure': pick(data, 'on_failure', FAILURE_MODES, 'Overall'),
        'primary_model': model(data, 'primary_model', 'Overall'),
        'backup_model': model(data, 'backup_model', 'Overall'),
        'min_accuracy': {}, 'step_overrides': {},
    }

    minimums, overrides = data.get('min_accuracy') or {}, data.get('step_overrides') or {}
    if not isinstance(minimums, dict) or not isinstance(overrides, dict):
        raise RoutingValidationError('min_accuracy and step_overrides must be objects.')
    for step, value in minimums.items():
        if step not in STEP_BY_KEY:
            raise RoutingValidationError(f"Unknown step '{step}'.")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 100:
            raise RoutingValidationError(f"{STEP_BY_KEY[step]['label']}: minimum accuracy must be 0 to 100.")
        cfg['min_accuracy'][step] = value

    choices = {'method': METHODS, 'priority': PRIORITIES, 'on_failure': FAILURE_MODES}
    for step, source in overrides.items():
        if step not in STEP_BY_KEY or not isinstance(source, dict):
            raise RoutingValidationError(f"Unknown step '{step}'.")
        label, override = STEP_BY_KEY[step]['label'], {}
        for field in OVERRIDE_FIELDS:
            if source.get(field):
                override[field] = (pick(source, field, choices[field], label) if field in choices
                                   else model(source, field, label))
        if override:
            cfg['step_overrides'][step] = override

    if cfg['enabled']:
        for step in STEPS:
            eff = effective(cfg, step['key'])
            if eff['method'] != 'fixed':
                continue
            if not eff['primary_model']:
                raise RoutingValidationError(f"{step['label']}: choose a primary model, or set an overall one.")
            if eff['on_failure'] == 'backup':
                if not eff['backup_model']:
                    raise RoutingValidationError(f"{step['label']}: choose a backup model, or set 'If the model fails' to Stop.")
                if model_key(eff['backup_model']) == model_key(eff['primary_model']):
                    raise RoutingValidationError(f"{step['label']}: the backup must be a different model from the primary.")
    return cfg


# ----------------------------------------------------------------- metrics

def _price_per_1m(approved: ApprovedModel):
    """(input, output) USD per 1M tokens, or None when nobody has set one.
    An unknown price is never treated as free."""
    if approved.input_per_1m is not None and approved.output_per_1m is not None:
        return approved.input_per_1m, approved.output_per_1m
    from app.services.llm_call_logger import _logging_config
    pricing = _logging_config().get('pricing', {}) or {}
    name = display_name(approved.model_key)
    # Longest match first, so "gpt-4o-mini" is not priced as "gpt-4o".
    for known in sorted((k for k in pricing if k != 'default'), key=len, reverse=True):
        if known.lower() in name:
            rates = pricing[known]
            return float(rates.get('input_per_1k') or 0) * 1000, float(rates.get('output_per_1k') or 0) * 1000
    return None


def _estimate_cost(approved: ApprovedModel, tokens) -> Optional[float]:
    if approved.cost_per_call is not None:
        return approved.cost_per_call
    if approved.model_key.startswith('ollama://'):
        return None
    price = _price_per_1m(approved)
    return None if price is None else (tokens[0] * price[0] + tokens[1] * price[1]) / 1e6


def _purpose_filter(step: dict):
    condition = LLMCallLog.purpose.like(step['purposes'][0] + '%')
    for prefix in step['purposes'][1:]:
        condition = condition | LLMCallLog.purpose.like(prefix + '%')
    return condition


def compute_metrics(org_key: str) -> dict:
    """{step: {model_key: {accuracy, tests, cost, latency_ms, supports_tools}}}"""
    approved = approved_models(org_key)
    user_ids = _org_user_ids(org_key)
    since = datetime.utcnow() - METRICS_WINDOW
    results = RoutingTestResult.query.filter_by(org_key=org_key).all()

    metrics = {}
    for step in STEPS:
        calls = (LLMCallLog.query
                 .filter(LLMCallLog.user_id.in_(user_ids), LLMCallLog.status == 'success',
                         LLMCallLog.created_at >= since, _purpose_filter(step))
                 .order_by(LLMCallLog.id.desc()).limit(5000).all())
        sized = [c for c in calls if c.prompt_tokens]
        tokens = (
            sum(c.prompt_tokens for c in sized) / len(sized),
            sum(c.completion_tokens or 0 for c in sized) / len(sized),
        ) if sized else DEFAULT_TOKENS

        durations: Dict[str, List[int]] = {}
        for call in calls:
            if call.duration_ms is not None:
                prefix = 'ollama' if call.provider == 'ollama' else 'api'
                durations.setdefault(model_key(f"{prefix}://{call.model}"), []).append(call.duration_ms)

        rows = {}
        for key, model in approved.items():
            tests = [r for r in results if r.step == step['key'] and r.model_key == key
                     and r.status in ('passed', 'failed')]
            passed = sum(r.status == 'passed' for r in tests)
            live = durations.get(key, [])
            timed = live if len(live) >= MIN_LATENCY_CALLS else (
                [r.step_latency_ms for r in tests if r.step_latency_ms is not None] or live)
            rows[key] = {
                'accuracy': round(100 * passed / len(tests), 1) if len(tests) >= MIN_TEST_CASES else None,
                'tests': len(tests),
                'cost': _estimate_cost(model, tokens),
                'latency_ms': int(median(timed)) if timed else None,
                'supports_tools': bool(model.supports_tools),
            }
        metrics[step['key']] = rows
    return metrics


def get_metrics(org_key: str) -> dict:
    row = get_settings(org_key)
    if row.metrics is None or row.metrics_at is None or datetime.utcnow() - row.metrics_at > METRICS_MAX_AGE:
        row.metrics = compute_metrics(org_key)
        row.metrics_at = datetime.utcnow()
        db.session.commit()
    return row.metrics


# ---------------------------------------------------------------- decision

def _normalised(value, values, higher_is_better=False) -> float:
    known = [v for v in values if v is not None]
    if value is None:
        return 0.0
    low, high = min(known), max(known)
    if high == low:
        return 1.0
    score = (value - low) / (high - low)
    return score if higher_is_better else 1.0 - score


def rank(candidates: List[dict], priority: str) -> List[dict]:
    """Best first. An unknown cost or latency always ranks last."""
    def high(value):
        return math.inf if value is None else value

    for c in candidates:
        c['score'] = round((
            _normalised(c['accuracy'], [x['accuracy'] for x in candidates], True)
            + _normalised(c['cost'], [x['cost'] for x in candidates])
            + _normalised(c['latency_ms'], [x['latency_ms'] for x in candidates])
        ) / 3, 4)
    order = {
        'accuracy': lambda c: (-c['accuracy'], high(c['cost']), high(c['latency_ms']), c['model_key']),
        'cost': lambda c: (high(c['cost']), -c['accuracy'], c['model_key']),
        'latency': lambda c: (high(c['latency_ms']), -c['accuracy'], high(c['cost']), c['model_key']),
        'balanced': lambda c: (-c['score'], -c['accuracy'], high(c['cost']), c['model_key']),
    }
    return sorted(candidates, key=order[priority])


def minimum_accuracy(cfg: dict, step: str) -> float:
    return (cfg.get('min_accuracy') or {}).get(step, STEP_BY_KEY[step]['min'])


def candidates_for(cfg: dict, step: str, metrics: dict, approved: Dict[str, ApprovedModel]):
    """(eligible, excluded) for Automatic. Excluded rows say why."""
    minimum = minimum_accuracy(cfg, step)
    eligible, excluded = [], []
    for key, model in approved.items():
        m = dict((metrics.get(step) or {}).get(key) or {}, model=model.model, model_key=key)
        for field in ('accuracy', 'cost', 'latency_ms'):
            m.setdefault(field, None)
        if STEP_BY_KEY[step]['tools'] and not model.supports_tools:
            m['why_not'] = 'does not support tool calling'
        elif m['accuracy'] is None:
            m['why_not'] = f"needs at least {MIN_TEST_CASES} test results (has {m.get('tests', 0)})"
        elif m['accuracy'] < minimum:
            m['why_not'] = f"accuracy {m['accuracy']:g}% is below the {minimum:g}% minimum"
        (excluded if m.get('why_not') else eligible).append(m)
    return eligible, excluded


def select(cfg: dict, step: str, metrics: dict, approved: Dict[str, ApprovedModel]) -> Route:
    """The routing decision for one step. Raises RoutingError when no
    approved model can run it."""
    eff, label = effective(cfg, step), STEP_BY_KEY[step]['label']
    allow_backup = eff['on_failure'] == 'backup'
    warning = ''

    if eff['method'] == 'automatic':
        eligible, _ = candidates_for(cfg, step, metrics, approved)
        if eligible:
            ranked = rank(eligible, eff['priority'])
            best = ranked[0]
            reason = {
                'accuracy': 'highest accuracy', 'cost': 'lowest cost',
                'latency': 'fastest', 'balanced': 'best balance of accuracy, cost and latency',
            }[eff['priority']]
            return Route(step, best['model'], ranked[1]['model'] if allow_backup and len(ranked) > 1 else None,
                         'automatic', eff['priority'],
                         f"{reason} among {len(ranked)} model(s) meeting the accuracy minimum")
        warning = 'No model meets the requirements for Automatic, so the fixed primary model is used.'

    primary = eff['primary_model']
    if not primary:
        raise RoutingError(
            f"No tested, approved model is available for the {label} step. "
            "Ask your administrator to check Model Routing.")
    if model_key(primary) not in approved:
        raise RoutingError(
            f"The model set for the {label} step ({display_name(primary)}) is no longer approved. "
            "Ask your administrator to check Model Routing.")
    backup = eff['backup_model'] if allow_backup else None
    if backup and (model_key(backup) not in approved or model_key(backup) == model_key(primary)):
        backup = None
    if not warning and STEP_BY_KEY[step]['tools'] and not approved[model_key(primary)].supports_tools:
        warning = 'This model is not marked as supporting tool calling, which this step relies on.'
    return Route(step, primary, backup, 'fixed', None,
                 'fallback: nothing eligible for Automatic' if eff['method'] == 'automatic' else 'fixed rule', warning)


def resolve_route(org_key: str, step: str) -> Optional[Route]:
    """None when routing is off - the existing model selection then applies."""
    row = get_settings(org_key)
    if not row.enabled or step not in STEP_BY_KEY:
        return None
    cfg = to_config(row)
    needs_metrics = effective(cfg, step)['method'] == 'automatic'
    return select(cfg, step, get_metrics(org_key) if needs_metrics else {}, approved_models(org_key))


def describe(org_key: str, cfg: dict) -> List[dict]:
    """What each step would run on under `cfg`, for the settings page."""
    metrics, approved = get_metrics(org_key), approved_models(org_key)
    rows = []
    for step in STEPS:
        key = step['key']
        eff = effective(cfg, key)
        row = {
            'step': key, 'label': step['label'], 'overridden': bool((cfg.get('step_overrides') or {}).get(key)),
            'method': eff['method'], 'priority': eff['priority'], 'min_accuracy': minimum_accuracy(cfg, key),
            'model': None, 'backup': None, 'reason': '', 'warning': '', 'excluded': [],
            'accuracy': None, 'cost': None, 'latency_ms': None,
        }
        if eff['method'] == 'automatic':
            row['excluded'] = [{'model': m['model'], 'why_not': m['why_not']}
                               for m in candidates_for(cfg, key, metrics, approved)[1]]
        try:
            route = select(cfg, key, metrics, approved)
            m = (metrics.get(key) or {}).get(model_key(route.model)) or {}
            row.update(model=route.model, backup=route.backup, reason=route.reason, warning=route.warning,
                       accuracy=m.get('accuracy'), cost=m.get('cost'), latency_ms=m.get('latency_ms'))
        except RoutingError as exc:
            row['warning'] = str(exc)
        rows.append(row)
    return rows
