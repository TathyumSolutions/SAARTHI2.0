"""
Saarthi Gateway MCP server - Saarthi as an MCP server for AI assistants
and agents (Claude Desktop, VS Code, Cursor, custom agents).

Built on the official MCP Python SDK (`mcp` package, MCPServer) with the
Streamable HTTP transport in stateless JSON mode: every request stands
alone, so any number of processes can serve it behind a load balancer and
nothing is held open between calls.

Authentication is the same Gateway API key as the REST API, sent as
`Authorization: Bearer sg_...`. The tools are thin wrappers over
app/services/gateway/service.py - the REST API runs the very same code.

Run it with app/services/gateway/asgi.py (see that file).
"""
from __future__ import annotations

import contextvars
import json
import os
from typing import Any, Literal, Optional

import anyio.to_thread
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from app.services.gateway import service as gateway
from app.services.gateway.keys import GatewayPrincipal, verify_key

MCP_PATH = "/mcp"
# Rows of an answer's table returned inline; the rest via get_result_rows.
INLINE_TABLE_ROWS = 50

SERVER_INSTRUCTIONS = (
    "Saarthi answers business questions in plain language over the user's connected data "
    "sources (databases, spreadsheets, documents, REST APIs and MCP servers). Use "
    "ask_question for any question about the user's data. Use list_data_sources and "
    "describe_data_source to see what data is available and what it contains. An answer "
    "with many rows returns a result_id; page through every row with get_result_rows."
)

# (user_id, api_key_id) of the verified caller, set per HTTP request by
# GatewayKeyAuthMiddleware. Ids rather than ORM objects: each tool runs in
# its own worker thread and loads them fresh in its own app context.
_caller: contextvars.ContextVar[Optional[tuple[int, int]]] = contextvars.ContextVar("saarthi_gateway_caller", default=None)


def _load_principal() -> GatewayPrincipal:
    """The caller, reloaded inside the current Flask app context. Rechecks
    the key, so one revoked mid-session stops working at once."""
    from app import db
    from app.models.gateway_api_key import GatewayApiKey
    from app.models.user import STATUS_ACTIVE, User

    caller = _caller.get()
    if caller is None:
        raise ToolError("Not authenticated.")
    user_id, key_id = caller
    user = db.session.get(User, user_id)
    key = db.session.get(GatewayApiKey, key_id)
    if (user is None or key is None or key.is_revoked or key.is_expired
            or user.status != STATUS_ACTIVE or not user.gateway_enabled):
        raise ToolError("This API key is no longer valid.")
    return GatewayPrincipal(user=user, api_key=key)


def _json_safe(value: Any) -> Any:
    # Rows straight from a database can hold Decimal/date values.
    return json.loads(json.dumps(value, default=str))


def build_mcp_server(flask_app) -> MCPServer:
    """The MCP server with Saarthi's tools; each runs in `flask_app`'s context."""

    def run(operation, *args, **kwargs):
        with flask_app.app_context():
            principal = _load_principal()
            try:
                return _json_safe(operation(principal, *args, **kwargs))
            except gateway.GatewayError as e:
                raise ToolError(e.message) from e

    server = MCPServer(
        name="saarthi",
        title="Saarthi",
        description="Ask questions over your company's data in plain language.",
        instructions=SERVER_INSTRUCTIONS,
        version="1.0.0",
    )

    read_only = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @server.tool(
        title="Ask Saarthi a question",
        annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True),
    )
    def ask_question(question: str, session_id: Optional[str] = None) -> dict[str, Any]:
        """Answer a natural-language question over the user's data sources.

        Returns the answer text, the SQL used (if any), up to 50 table rows, chart
        metadata and insights. When the answer has more rows, result_id and
        result_row_count are set: page through every row with get_result_rows.
        Pass the returned session_id back to ask a follow-up question in context.
        """
        result = run(gateway.ask_question, question, channel=gateway.CHANNEL_MCP, session_id=session_id)
        table = result.get("table") or []
        result["table"] = table[:INLINE_TABLE_ROWS]
        result["table_truncated"] = len(table) > INLINE_TABLE_ROWS
        result.pop("steps", None)
        return result

    @server.tool(title="List data sources", annotations=read_only)
    def list_data_sources(
        type: Optional[Literal["database", "file", "api", "mcp"]] = None,
    ) -> dict[str, Any]:
        """List the data sources the user can query: databases and spreadsheets
        (database), documents (file), REST API integrations (api) and MCP servers (mcp)."""
        items = run(gateway.list_data_sources, type)
        return {"datasources": items, "count": len(items)}

    @server.tool(title="Describe a data source", annotations=read_only)
    def describe_data_source(type: Literal["database", "file", "api", "mcp"], id: int) -> dict[str, Any]:
        """What Saarthi knows about one data source (type and id from
        list_data_sources): its tables and columns, documents, or tools."""
        return run(gateway.describe_data_source, type, id)

    @server.tool(title="Get result rows", annotations=read_only)
    def get_result_rows(result_id: str, offset: int = 0, limit: int = 200) -> dict[str, Any]:
        """A page of every row behind an answer, by the result_id ask_question
        returned (kept for 7 days). limit is at most 1000."""
        return run(gateway.get_result_rows, result_id, offset=offset, limit=limit)

    return server


class GatewayKeyAuthMiddleware:
    """ASGI middleware: every HTTP request must carry a valid Gateway API
    key as a Bearer token; the verified caller is put on `_caller` for the
    tools. Lifespan and other scopes pass straight through."""

    def __init__(self, app, flask_app):
        self.app = app
        self.flask_app = flask_app

    def _verify(self, token: Optional[str]) -> Optional[tuple[int, int]]:
        with self.flask_app.app_context():
            principal = verify_key(token, channel=gateway.CHANNEL_MCP)
            return (principal.user.id, principal.api_key.id) if principal else None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        scheme, _, token = headers.get("authorization", "").partition(" ")
        caller = None
        if scheme.lower() == "bearer" and token.strip():
            caller = await anyio.to_thread.run_sync(self._verify, token.strip())
        if caller is None:
            await _send_unauthorized(send)
            return

        reset = _caller.set(caller)
        try:
            await self.app(scope, receive, send)
        finally:
            _caller.reset(reset)


async def _send_unauthorized(send) -> None:
    body = json.dumps({
        "error": "invalid_token",
        "error_description": "Send a valid Saarthi Gateway API key as 'Authorization: Bearer sg_...'. "
                             "Create one in Saarthi under Settings > Saarthi Gateway.",
    }).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": 401,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"www-authenticate", b'Bearer realm="Saarthi Gateway", error="invalid_token"'),
        ],
    })
    await send({"type": "http.response.body", "body": body})


def _transport_security() -> TransportSecuritySettings:
    """DNS-rebinding protection: off unless GATEWAY_MCP_ALLOWED_HOSTS lists
    the Host values to accept (comma-separated, e.g. "saarthi.example.com,
    saarthi.example.com:5002"). Every request needs an API key regardless,
    which a browser page can't supply on its own."""
    hosts = [h.strip() for h in os.getenv("GATEWAY_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if not hosts:
        return TransportSecuritySettings(enable_dns_rebinding_protection=False)
    origins = [o.strip() for o in os.getenv("GATEWAY_MCP_ALLOWED_ORIGINS", "").split(",") if o.strip()]
    return TransportSecuritySettings(enable_dns_rebinding_protection=True,
                                     allowed_hosts=hosts, allowed_origins=origins)


def build_asgi_app(flask_app):
    """The complete ASGI app: MCP at /mcp, behind Gateway key auth."""
    mcp_app = build_mcp_server(flask_app).streamable_http_app(
        streamable_http_path=MCP_PATH,
        stateless_http=True,
        json_response=True,
        transport_security=_transport_security(),
        host="0.0.0.0",
    )
    return GatewayKeyAuthMiddleware(mcp_app, flask_app)
