"""
Move saved model selections off retired GPT models, onto the ones in .env.

OPENAI_MODEL / OPENAI_MINI_MODEL only cover the models the app picks itself.
What users configured or selected is stored in the database and keeps
calling the old model until it is changed here:

    gpt-4o, gpt-4.1            -> OPENAI_MODEL
    gpt-4o-mini, gpt-4.1-mini  -> OPENAI_MINI_MODEL

(with or without "api://" or a date suffix), in ModelConfiguration (model,
step_overrides, and a name that is just the old model's name) and
UserModelPipeline (main_model, step_models), and in Model Routing (approved
models, and the primary / backup models). API keys are not touched, and
call logs keep the model that was really used.

A configuration with its own endpoint (Azure OpenAI, a gateway) is skipped:
its model name is a deployment name on that endpoint. So are the selections
of users who can see such a configuration. Both are listed for manual review.

Saved evaluation settings (Evaluation > judge model, tested models,
schedules) are not changed: past runs and evaluator versions record the
model they used. Pick the new model there by hand.

Shows what would change and saves nothing unless --apply is given.
Safe to re-run.

Usage:
    python scripts/switch_retired_gpt_models.py            # preview
    python scripts/switch_retired_gpt_models.py --apply    # save
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import create_app, db
from app.models.model_config import ModelConfiguration
from app.models.model_routing import ApprovedModel, ModelRoutingSettings
from app.models.user import User
from app.models.user_model_pipeline import UserModelPipeline
from app.services.model_routing_service import model_key, runtime_name
from app.services.openai_models import openai_mini_model, openai_model

_RETIRED = re.compile(r"(api://)?gpt-4(?:o|\.1)(-mini)?(?:-\d{4}-\d{2}-\d{2})?", re.IGNORECASE)


def replacement_for(value):
    """The new model for a retired one (keeping any "api://"), else None."""
    match = _RETIRED.fullmatch(str(value or "").strip())
    if not match:
        return None
    return (match.group(1) or "") + (openai_mini_model() if match.group(2) else openai_model())


def _replace_steps(steps):
    """({step: model} with retired models replaced, [change descriptions])."""
    new, changes = {}, []
    for step, model in steps.items():
        replacement = replacement_for(model)
        new[step] = replacement or model
        if replacement:
            changes.append(f"{step}: {model} -> {replacement}")
    return new, changes


def _settings(row):
    return row.settings if isinstance(row.settings, dict) else {}


def _company(row):
    return str(row.company_code or _settings(row).get("company_code") or "").strip()


def _has_own_endpoint(row):
    base_url = str(_settings(row).get("base_url") or "")
    return bool(base_url) and "api.openai.com" not in base_url


def switch(apply=False):
    """Returns (number of rows changed, number of rows needing review)."""
    for model in (openai_model(), openai_mini_model()):
        if replacement_for(model):
            raise SystemExit(f"'{model}' in .env is itself being retired. Set OPENAI_MODEL and "
                             "OPENAI_MINI_MODEL to the new models, recreate the containers, and run this again.")

    rows = ModelConfiguration.query.order_by(ModelConfiguration.id).all()
    endpoint_rows = [r for r in rows if replacement_for(r.model) and _has_own_endpoint(r)]
    endpoint_users = {r.user_id for r in endpoint_rows}
    endpoint_companies = {_company(r) for r in endpoint_rows} - {""}
    company_of = {u.id: str(u.company_code or "").strip() for u in User.query.all()}

    def uses_endpoint(user_id):
        return user_id in endpoint_users or company_of.get(user_id) in endpoint_companies

    changed = review = 0

    def report(label, changes, skip_reason):
        nonlocal changed, review
        if not changes:
            return False
        print(f"{'SKIP  ' if skip_reason else 'CHANGE'} {label}")
        for change in changes:
            print(f"         {change}")
        if skip_reason:
            print(f"         review by hand: {skip_reason}")
            review += 1
            return False
        changed += 1
        return True

    for row in rows:
        new_model = replacement_for(row.model)
        changes = [f"model: {row.model} -> {new_model}"] if new_model else []
        # "GPT-4o Mini" as a label would now be wrong; any other name is kept.
        new_name = replacement_for(re.sub(r"\s+", "-", str(row.name or "").strip())) if new_model else None
        if new_name:
            changes.append(f"name: {row.name} -> {new_name}")
        overrides = _settings(row).get("step_overrides")
        new_overrides, step_changes = _replace_steps(overrides if isinstance(overrides, dict) else {})
        changes += step_changes

        reason = None
        if _has_own_endpoint(row):
            reason = "has its own endpoint"
        elif row.name == "global_default" and uses_endpoint(row.user_id):
            reason = "its owner has a GPT model on a custom endpoint"
        if report(f"configuration {row.id} '{row.name}' (user {row.user_id})", changes, reason):
            row.model = new_model or row.model
            row.name = new_name or row.name
            if step_changes:
                # JSON column: reassign so SQLAlchemy sees the change.
                row.settings = {**_settings(row), "step_overrides": new_overrides}

    for pipeline in UserModelPipeline.query.order_by(UserModelPipeline.id).all():
        new_main = replacement_for(pipeline.main_model)
        changes = [f"main model: {pipeline.main_model} -> {new_main}"] if new_main else []
        steps = pipeline.step_models if isinstance(pipeline.step_models, dict) else {}
        new_steps, step_changes = _replace_steps(steps)
        changes += step_changes
        reason = "this user has a GPT model on a custom endpoint" if uses_endpoint(pipeline.user_id) else None
        if report(f"model selection of user {pipeline.user_id}", changes, reason):
            pipeline.main_model = new_main or pipeline.main_model
            if step_changes:
                pipeline.step_models = new_steps

    def org_uses_endpoint(org_key):
        kind, _, value = org_key.partition(":")
        return value in endpoint_companies if kind == "company" else int(value) in endpoint_users

    for row in ApprovedModel.query.order_by(ApprovedModel.id).all():
        new = replacement_for(row.model)
        reason = "a GPT model there is on a custom endpoint" if org_uses_endpoint(row.org_key) else None
        if report(f"approved model of {row.org_key}", [f"{row.model} -> {new}"] if new else [], reason):
            new = runtime_name(new)
            if ApprovedModel.query.filter_by(org_key=row.org_key, model_key=model_key(new)).first():
                db.session.delete(row)
            else:
                # Prices were for the old model.
                row.model, row.model_key, row.input_per_1m, row.output_per_1m = new, model_key(new), None, None
            db.session.flush()

    for row in ModelRoutingSettings.query.order_by(ModelRoutingSettings.id).all():
        fields = {f: replacement_for(getattr(row, f)) for f in ("primary_model", "backup_model")}
        changes = [f"{f}: {getattr(row, f)} -> {new}" for f, new in fields.items() if new]
        new_overrides = {}
        for step, override in (row.step_overrides or {}).items():
            new_overrides[step], step_changes = _replace_steps(override)
            changes += [f"{step} {c}" for c in step_changes]
        reason = "a GPT model there is on a custom endpoint" if org_uses_endpoint(row.org_key) else None
        if report(f"model routing of {row.org_key}", changes, reason):
            for field, new in fields.items():
                if new:
                    setattr(row, field, runtime_name(new))
            row.step_overrides = new_overrides
        row.metrics_at = None

    if apply:
        db.session.commit()
        print(f"\nSaved: {changed} row(s) switched, {review} left for review.")
    else:
        db.session.rollback()
        print(f"\nPreview only, nothing saved: {changed} row(s) would change, {review} need review."
              "\nRun again with --apply to save.")
    return changed, review


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Move saved selections off retired GPT models.")
    parser.add_argument("--apply", action="store_true", help="save the changes (default: preview only)")
    args = parser.parse_args()
    app = create_app(os.getenv("FLASK_ENV", "development"))
    with app.app_context():
        switch(apply=args.apply)
