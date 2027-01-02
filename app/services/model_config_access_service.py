"""
Model Configuration access and budget enforcement.

"Configured Models" (AI & Models > Configure New Model, backed by
ModelConfiguration - see app/routes/model_config_routes.py) is the one
place LLM provider/model/API-key settings are registered in this app.
Access to another user's configuration is granted the same way access to
a DatabaseConnection/ApiConnector/FileResource is granted: an admin-curated
Resource Mapping row (resource_type='llm', resource_id=ModelConfiguration.id)
- see app/routes/resource_mapping_routes.py. A grant may also carry a
daily_budget; once today's spend against that configuration (summed from
LLMCallLog) reaches it, the configuration is treated as unavailable to that
user until the next day.

This module is additive: it does not change how any existing LLM call site
resolves its model/credentials today (see app/services/llm_service.py,
model_selection_service.py). Callers that want budget-enforced, per-user
configuration selection should call resolve_configuration_for_user() before
building their LLM client, and pass the returned configuration's id as
model_configuration_id into record_llm_call()/tracked_invoke() so usage is
attributed back to it.
"""
from datetime import datetime, timedelta

from app import db
from app.models.model_config import ModelConfiguration
from app.models.resource_mapping import ResourceMapping
from app.models.llm_call_log import LLMCallLog

# Bookkeeping rows ModelConfiguration uses internally (the per-user default
# pointer, seeded open-source defaults) aren't real user-registered
# configurations and should never show up as grantable/allocatable.
_INTERNAL_CONFIG_NAMES = ('global_default',)


def get_user_model_configurations(user_id, company_code=None):
    """Every ModelConfiguration this user may use: their own, plus any
    granted to them via Resource Mapping. Same own+granted+dedupe pattern
    as database_routes.get_databases()."""
    own = ModelConfiguration.query.filter(
        ModelConfiguration.user_id == user_id,
        ~ModelConfiguration.name.in_(_INTERNAL_CONFIG_NAMES),
    ).all()

    granted_ids = [
        m.resource_id for m in ResourceMapping.query.filter_by(
            resource_type='llm', user_id=user_id
        ).all()
    ]
    granted = ModelConfiguration.query.filter(
        ModelConfiguration.id.in_(granted_ids)
    ).all() if granted_ids else []

    seen_ids = set()
    configs = []
    for cfg in own + granted:
        if cfg.id not in seen_ids:
            seen_ids.add(cfg.id)
            configs.append(cfg)
    return configs


def get_allocation(user_id, model_configuration_id):
    """The ResourceMapping grant (with its daily_budget, if any) tying this
    user to this configuration - None if the configuration is the user's
    own (unlimited, no grant row exists) or not allocated to them at all."""
    return ResourceMapping.query.filter_by(
        resource_type='llm', resource_id=model_configuration_id, user_id=user_id
    ).first()


def get_daily_usage(user_id, model_configuration_id, on_date=None):
    """Sum of LLMCallLog.cost for this user+configuration since the start
    of on_date (default: today, UTC)."""
    day_start = datetime.combine((on_date or datetime.utcnow()).date(), datetime.min.time())
    day_end = day_start + timedelta(days=1)
    total = db.session.query(db.func.coalesce(db.func.sum(LLMCallLog.cost), 0.0)).filter(
        LLMCallLog.user_id == user_id,
        LLMCallLog.model_configuration_id == model_configuration_id,
        LLMCallLog.created_at >= day_start,
        LLMCallLog.created_at < day_end,
    ).scalar()
    return float(total or 0.0)


def get_budget_status(user_id, model_configuration_id):
    """{'daily_budget', 'budget_currency', 'used_today', 'remaining', 'exceeded'}
    for this user's allocation of this configuration. daily_budget/remaining
    are None when the grant has no cap (or the user owns the configuration
    outright, i.e. there is no grant row)."""
    allocation = get_allocation(user_id, model_configuration_id)
    used_today = get_daily_usage(user_id, model_configuration_id)
    daily_budget = float(allocation.daily_budget) if allocation and allocation.daily_budget is not None else None
    remaining = (daily_budget - used_today) if daily_budget is not None else None
    return {
        'daily_budget': daily_budget,
        'budget_currency': allocation.budget_currency if allocation else 'USD',
        'used_today': used_today,
        'remaining': remaining,
        'exceeded': remaining is not None and remaining <= 0,
    }


def resolve_configuration_for_user(user_id, company_code=None, provider=None, model=None):
    """Picks the best active, in-budget ModelConfiguration this user may
    use, preferring one matching `provider`/`model` when given. Returns the
    ModelConfiguration, or None if nothing usable is allocated - callers
    should fall back to their existing model-resolution behavior (e.g.
    model_selection_service.get_model_for_step) in that case."""
    candidates = get_user_model_configurations(user_id, company_code)

    def _matches(c):
        if provider and (c.provider or '').lower() != provider.lower():
            return False
        if model and c.model != model:
            return False
        return True

    for predicate in (lambda c: _matches(c), lambda c: not provider and not model):
        for cfg in candidates:
            if predicate(cfg):
                if not get_budget_status(user_id, cfg.id)['exceeded']:
                    return cfg
    return None


def _bare_model(name):
    return str(name or '').split('://', 1)[-1].strip().lower()


def configuration_for_model(user_id, model_name):
    """The ModelConfiguration this user's call to `model_name` runs on: their
    own configuration of that model first, else one granted to them. None
    when they have none (e.g. a server-wide default model)."""
    if user_id is None or not model_name:
        return None
    wanted = _bare_model(model_name)
    own, granted = [], []
    for cfg in get_user_model_configurations(user_id):
        if _bare_model(cfg.model) == wanted:
            (own if cfg.user_id == user_id else granted).append(cfg)
    return (own + granted)[0] if (own or granted) else None


def budget_exceeded_message(user_id, model_name):
    """A message for the user when today's budget for this model is used up,
    else None. Only a granted configuration with a daily budget can run out;
    a user's own configuration has no cap."""
    cfg = configuration_for_model(user_id, model_name)
    if cfg is None:
        return None
    status = get_budget_status(user_id, cfg.id)
    if not status['exceeded']:
        return None
    return (f"Today's AI budget for {cfg.name or cfg.model} is used up "
            f"({status['used_today']:.2f} of {status['daily_budget']:.2f} {status['budget_currency']}). "
            "It resets tomorrow - or ask your admin to raise it.")


def saved_model_credentials(model_name, user_id):
    """(api_key, base_url) this user may use for a model: from a
    configuration they saved, or one an admin granted them in Resource
    Mapping. Being in the same company is not enough, and another company's
    row is never used - not even its endpoint, because the question and its
    data would be sent there."""
    from app.services.model_routing_service import model_key
    from app.utils.crypto import decrypt
    wanted = model_key(model_name)
    if not wanted or user_id is None:
        return "", ""
    for cfg in get_user_model_configurations(user_id):
        settings = cfg.settings if isinstance(cfg.settings, dict) else {}
        if model_key(cfg.model) == wanted and (settings.get("custom_key") or settings.get("base_url")):
            return decrypt(settings.get("custom_key") or "") or "", settings.get("base_url") or ""
    return "", ""
