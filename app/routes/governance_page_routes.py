"""
Governance pages (left menu > Governance): Security Guardrails and
Evaluators.

These routes only serve the page shells. Pages here, like the rest of
the app, have no server-side session (the JWT lives in the browser), so
access is enforced where the data is: every Guardrails and Evaluator API
returns 403 to anyone who is not an admin or superadmin, and the menu
hides the section from them.
"""
from flask import Blueprint, redirect, render_template, url_for

from app.utils.static_assets import asset_url_context

bp = Blueprint('governance_pages', __name__)
bp.app_context_processor(asset_url_context)


@bp.route('/governance/security-guardrails')
def security_guardrails_page():
    """Input and output guardrails, the providers that run them, and their token use."""
    return render_template('governance/security_guardrails.html')


@bp.route('/governance/security-guardrails/settings')
def security_guardrails_settings_page():
    """Shared settings: general, grounding, providers, messages, test console, violations."""
    return render_template('governance/security_guardrails_settings.html')


@bp.route('/governance/model-routing')
def model_routing_page():
    """Approved models, which model runs each step, accuracy tests and usage."""
    return render_template('model_routing.html')


@bp.route('/governance/evaluators')
def evaluators_page():
    """Evaluator: overview, simulator, evaluators, datasets, suites, runs, live & review."""
    return render_template('governance/evaluators.html')


@bp.route('/management/guardrails')
def legacy_guardrails_page():
    """The old Management > Guardrails & Governance address."""
    return redirect(url_for('governance_pages.security_guardrails_page'), code=301)
