"""What the Evaluator page needs to draw its forms."""
from flask import jsonify

from app.services.evaluation import datasets, judge, stages
from app.services.evaluation.rules import public_types
from app.services.evaluation.sql_runner import connections_for

from . import bp
from ._common import api


@bp.get("/meta")
@api
def meta(scope):
    from app.models.company import Company
    from app.services.evaluation.access import pipeline_user
    from app.services.model_selection_service import get_available_models

    run_user = pipeline_user(scope)
    models = get_available_models(user_id=run_user.id, company_code=scope.company_code)
    companies = []
    if scope.superadmin:
        companies = [{"code": c.company_code, "name": getattr(c, "company_name", None) or c.company_code}
                     for c in Company.query.order_by(Company.company_code).all()]
    try:
        connections = connections_for(run_user.id)
    except Exception:
        connections = []
    return jsonify({
        "scope": {"key": scope.key, "company_code": scope.company_code, "superadmin": scope.superadmin,
                  "cross_company": scope.cross_company, "can_edit_builtin": scope.superadmin},
        "stages": stages.public_stages(), "routes": list(stages.ROUTES), "route_labels": stages.ROUTE_LABELS,
        "rule_types": public_types(), "templates": judge.public_templates(), "scales": list(judge.SCALES),
        "models": models, "connections": connections, "companies": companies,
        "columns": {k: [{"key": c, "label": label} for c, label in cols] for k, cols in datasets.COLUMNS.items()},
        "step_keys": ["query_simplifier", "query_sense", "query_validator", "sql_generator", "query_formatter",
                      "data_insight_generator", "data_visualizer"],
    })
