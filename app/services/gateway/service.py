"""
Saarthi Gateway service - the one implementation behind both outbound
protocols: the REST API (/api/v1/*, app/routes/api_v1_routes.py) and the
MCP server (app/services/gateway/mcp_server.py).

Every operation takes a GatewayPrincipal (the user a key or login token
acts as) and answers exactly what that user could get in the app: the
same router, guardrails, model selection, visual bundle and data-source
visibility. Nothing here knows about HTTP or MCP.
"""
from __future__ import annotations

import io
import uuid
from typing import Any, Dict, List, Optional

from app import db
from app.models.gateway_api_key import SCOPE_EXPORT, SCOPE_QUERY, SCOPE_READ
from app.services.gateway.keys import GatewayPrincipal

CHANNEL_API = "API"
CHANNEL_MCP = "MCP"
CHANNELS = (CHANNEL_API, CHANNEL_MCP)

DATASOURCE_TYPES = ("database", "file", "api", "mcp")
MAX_QUERY_CHARS = 4000
MAX_ROWS_PAGE = 1000

_router_service = None


class GatewayError(Exception):
    """An operation that can't be done, with the HTTP status that fits it
    (the MCP server turns it into a tool error with the same message)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _router():
    # Built on first use: RouterService pulls in the whole LLM stack.
    global _router_service
    if _router_service is None:
        from app.services.router_service import RouterService
        _router_service = RouterService()
    return _router_service


def require_scope(principal: GatewayPrincipal, scope: str) -> None:
    if not principal.has_scope(scope):
        raise GatewayError(f"This API key does not have the '{scope}' scope.", 403)


def _tag_query_log(query_code: Optional[str], channel: str, principal: GatewayPrincipal) -> None:
    """Marks the QueryLog row the router wrote for this answer with where
    it came from, so Query Logs can tell UI, API and MCP questions apart."""
    if not query_code:
        return
    from app.models.query_log import QueryLog
    try:
        row = QueryLog.query.filter_by(query_code=query_code).first()
        if row is not None:
            row.channel = channel
            row.api_key_id = principal.api_key.id if principal.api_key else None
            db.session.commit()
    except Exception as e:
        db.session.rollback()
        print(f"⚠️ [Gateway] Could not tag query {query_code} with channel {channel}: {e}")


def ask_question(principal: GatewayPrincipal, query: str, *, channel: str,
                 model: Optional[str] = None, session_id: Optional[str] = None,
                 chat_history: Optional[list] = None,
                 system_instructions: str = "") -> Dict[str, Any]:
    """Answers a natural-language question over the user's data sources."""
    require_scope(principal, SCOPE_QUERY)
    query = (query or "").strip()
    if not query:
        raise GatewayError("query is required.")
    if len(query) > MAX_QUERY_CHARS:
        raise GatewayError(f"query must be {MAX_QUERY_CHARS} characters or fewer.")
    if chat_history is not None and not isinstance(chat_history, list):
        raise GatewayError("chat_history must be a list of messages.")

    from app.routes.chat_routes import resolve_model_credentials
    from app.services.guardrails.pipeline import run_guarded
    from app.services.model_selection_service import get_user_main_model
    from app.services.result_export_service import save_result_export
    from app.services.visual_bundle import attach_visual_bundle

    user = principal.user
    instructions = user.effective_query_instructions(system_instructions or "")
    model_name = model or get_user_main_model(user.id)
    if not model_name:
        raise GatewayError("No model given and none is selected in Settings > Model Selection.")
    company_code = user.company_code or "default_company"
    custom_key, _ = resolve_model_credentials(model_name, company_code, user_id=user.id)
    from app.services.model_config_access_service import budget_exceeded_message
    budget_message = budget_exceeded_message(user.id, model_name)
    if budget_message:
        raise GatewayError(budget_message, status=429)
    # Each call gets its own session unless the caller continues one, so
    # concurrent outside callers never share live-step streams.
    from app.services.conversation_context import load_recent_turns, record_exchange
    continuing = bool(session_id)
    session_id = str(session_id) if session_id else f"gw-{uuid.uuid4().hex[:16]}"
    # A caller that continues a session (passes back the session_id an
    # earlier answer returned) gets that session's stored turns as context,
    # unless it sends its own chat_history.
    if chat_history is None and continuing:
        chat_history = load_recent_turns(session_id, user.id)

    response = run_guarded(
        _router(),
        query,
        channel="api",  # guardrail policy channel: every outside caller
        user=user,
        model_name=model_name,
        session_id=session_id,
        custom_key=custom_key,
        chat_history=chat_history,
        system_instructions=instructions,
        company_code=user.company_code,
        user_id=user.id,
    )
    attach_visual_bundle(response, query, instructions)
    record_exchange(session_id, user.id, user.company_code, query, response)

    query_code = response.get("query_code")
    _tag_query_log(query_code, channel, principal)
    export = save_result_export(response.get("table"), user.id, query)

    return {
        "answer": response.get("answer"),
        "sql": response.get("sql"),
        "table": response.get("table", []),
        "chart": response.get("chart", {}),
        "insights": response.get("insights", []),
        "steps": response.get("steps", []),
        "guardrails": response.get("guardrails"),
        "query_code": query_code,
        "session_id": session_id,
        "model": model_name,
        "result_id": export["id"] if export else None,
        "result_row_count": export["row_count"] if export else None,
    }


_PUBLIC_DATASOURCE_FIELDS = (
    "id", "type", "category", "name", "subtype", "description", "status", "access", "created_at", "tool_count",
)


def list_data_sources(principal: GatewayPrincipal, datasource_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every data source the user can see (own + granted)."""
    require_scope(principal, SCOPE_READ)
    if datasource_type and datasource_type not in DATASOURCE_TYPES:
        raise GatewayError(f"type must be one of: {', '.join(DATASOURCE_TYPES)}.")
    from app.routes.datasource_routes import get_visible_datasources

    items = get_visible_datasources(principal.user)
    if datasource_type:
        items = [d for d in items if d["type"] == datasource_type]
    return [{k: d.get(k) for k in _PUBLIC_DATASOURCE_FIELDS if k in d} for d in items]


def describe_data_source(principal: GatewayPrincipal, datasource_type: str, datasource_id: int) -> Dict[str, Any]:
    """What the AI router knows about one data source: tables and columns,
    documents, or tools - the same as the Knowledge Base "Details" view."""
    require_scope(principal, SCOPE_READ)
    from app.routes.datasource_routes import _TYPE_MODELS, can_view_datasource, datasource_metadata

    if datasource_type not in _TYPE_MODELS:
        raise GatewayError(f"type must be one of: {', '.join(DATASOURCE_TYPES)}.")
    model, _field = _TYPE_MODELS[datasource_type]
    resource = db.session.get(model, int(datasource_id))
    # Not found and not allowed read the same, so ids can't be probed.
    if resource is None or not can_view_datasource(principal.user, datasource_type, resource):
        raise GatewayError("Data source not found.", 404)
    summary, _full = datasource_metadata(principal.user.id, datasource_type, resource)
    return {"id": resource.id, "type": datasource_type, "summary": summary}


def _load_result(principal: GatewayPrincipal, result_id: str) -> Dict[str, Any]:
    from app.services.result_export_service import load_result_export
    export = load_result_export(str(result_id or ""), principal.user.id)
    if not export:
        raise GatewayError("This result has expired or is not available.", 404)
    return export


def get_result_rows(principal: GatewayPrincipal, result_id: str, offset: int = 0,
                    limit: int = 200) -> Dict[str, Any]:
    """A page of the full rows behind an answer (its result_id)."""
    require_scope(principal, SCOPE_READ)
    try:
        offset = max(0, int(offset))
        limit = min(MAX_ROWS_PAGE, max(1, int(limit)))
    except (TypeError, ValueError):
        raise GatewayError("offset and limit must be whole numbers.")
    export = _load_result(principal, result_id)
    rows = export.get("rows") or []
    return {
        "result_id": result_id,
        "columns": export.get("columns") or [],
        "rows": rows[offset:offset + limit],
        "offset": offset,
        "limit": limit,
        "row_count": len(rows),
        "has_more": offset + limit < len(rows),
    }


def export_result(principal: GatewayPrincipal, result_id: str) -> tuple[io.BytesIO, str]:
    """The full rows behind an answer as an Excel workbook."""
    require_scope(principal, SCOPE_EXPORT)
    from app.services.result_export_service import build_result_workbook, export_filename
    export = _load_result(principal, result_id)
    return build_result_workbook(export), export_filename(export)
