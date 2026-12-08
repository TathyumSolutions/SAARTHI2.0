"""Governance > Evaluators API (/api/evaluators). One module per area."""
from flask import Blueprint

bp = Blueprint("evaluators", __name__, url_prefix="/api/evaluators")

from . import admin_api, datasets_api, library, meta, runs_api, simulator_api, suites_api  # noqa: E402,F401
