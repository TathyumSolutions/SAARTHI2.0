"""
MCP client for MCP servers registered as data sources (Data Sources >
Integrations > MCP Servers), on the official MCP Python SDK (`mcp.Client`,
Streamable HTTP transport; the protocol version is negotiated with the
server, old or new).

Two entry points, both synchronous for the Flask/gunicorn request path:
- discover(): connect, read the server's identity and list its tools
  (Test Connection / Sync on the Integrations page).
- call_tool(): call one tool while answering a question (the router's
  API track, app/services/api_services.py).

Every call re-checks the URL against the SSRF guard (DNS can change after
registration), sends the connector's saved credential, and is bounded by a
timeout. The SDK only follows redirects that stay on the same origin.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from app.models.mcp_connector import AUTH_API_KEY, AUTH_BEARER, McpConnector
from app.utils.crypto import decrypt
from app.utils.network_guard import is_safe_url
from app.utils.redaction import redact_secrets

DISCOVER_TIMEOUT_SECONDS = 30
CALL_TIMEOUT_SECONDS = 60
MAX_TOOL_PAGES = 20
MAX_RESULT_CHARS = 20000
# OpenAI-compatible function names: ^[a-zA-Z0-9_-]{1,64}$
_TOOL_NAME_MAX = 64


class McpClientError(Exception):
    """A connection or call that failed, with a message fit for the user."""


@dataclass
class McpToolResult:
    text: str
    structured: Any
    is_error: bool


def auth_headers(auth_type: Optional[str], auth_header: Optional[str], token: Optional[str]) -> Dict[str, str]:
    """Request headers for a connector's credential (token already decrypted)."""
    if not token:
        return {}
    if auth_type == AUTH_BEARER:
        return {"Authorization": f"Bearer {token}"}
    if auth_type == AUTH_API_KEY:
        header = (auth_header or "").strip() or "X-API-Key"
        return {header: token}
    return {}


def _check_url(server_url: str) -> None:
    if not re.match(r"^https?://", server_url or "", re.IGNORECASE):
        raise McpClientError("The server URL must start with http:// or https://.")
    safe, reason = is_safe_url(server_url)
    if not safe:
        raise McpClientError(f"This server URL can't be used: {reason}")


def _run(coro_factory, timeout: float):
    """Runs an async MCP exchange to completion from synchronous code,
    bounded by `timeout` seconds."""
    async def bounded():
        with anyio.fail_after(timeout):
            return await coro_factory()

    try:
        return asyncio.run(bounded())
    except McpClientError:
        raise
    except TimeoutError:
        raise McpClientError(f"The MCP server did not answer within {int(timeout)} seconds.")
    except BaseException as e:  # ExceptionGroup from the SDK's task groups included
        raise McpClientError(f"Could not talk to the MCP server: {_root_message(e)}") from e


def _root_message(error: BaseException) -> str:
    while isinstance(error, BaseExceptionGroup) and error.exceptions:
        error = error.exceptions[0]
    return redact_secrets(str(error) or type(error).__name__)[:300]


def _connect(server_url: str, headers: Dict[str, str]):
    http_client = httpx2.AsyncClient(headers=headers, timeout=httpx2.Timeout(30.0, read=CALL_TIMEOUT_SECONDS))
    client = Client(streamable_http_client(server_url, http_client=http_client),
                    read_timeout_seconds=CALL_TIMEOUT_SECONDS)
    return http_client, client


def discover(server_url: str, auth_type: Optional[str] = None, auth_header: Optional[str] = None,
             token: Optional[str] = None) -> Dict[str, Any]:
    """Connects and lists the server's tools.
    Returns {"server_info": {...}, "tools": [{name, title, description, input_schema}]}."""
    _check_url(server_url)
    headers = auth_headers(auth_type, auth_header, token)

    async def exchange():
        http_client, client = _connect(server_url, headers)
        async with http_client, client:
            tools: List[Dict[str, Any]] = []
            cursor = None
            for _ in range(MAX_TOOL_PAGES):
                page = await client.list_tools(cursor=cursor)
                for t in page.tools:
                    tools.append({
                        "name": t.name,
                        "title": t.title,
                        "description": redact_secrets(t.description or ""),
                        "input_schema": t.input_schema or {"type": "object", "properties": {}},
                    })
                cursor = page.next_cursor
                if not cursor:
                    break
            info = client.server_info
            return {
                "server_info": {
                    "name": info.name if info else None,
                    "version": info.version if info else None,
                    "protocol_version": client.protocol_version,
                },
                "tools": tools,
            }

    return _run(exchange, DISCOVER_TIMEOUT_SECONDS)


def call_tool(connector: McpConnector, tool_name: str, arguments: Optional[Dict[str, Any]]) -> McpToolResult:
    """Calls one enabled tool of a registered connector."""
    if tool_name not in (connector.enabled_tools or []):
        raise McpClientError(f"The tool '{tool_name}' is not enabled for {connector.name}.")
    _check_url(connector.server_url)
    headers = auth_headers(connector.auth_type, connector.auth_header,
                           decrypt(connector.auth_token) if connector.auth_token else None)

    async def exchange():
        http_client, client = _connect(connector.server_url, headers)
        async with http_client, client:
            return await client.call_tool(tool_name, arguments or {})

    result = _run(exchange, CALL_TIMEOUT_SECONDS)
    texts = [block.text for block in (result.content or []) if getattr(block, "type", None) == "text"]
    text = "\n".join(texts)
    if not text and result.structured_content is not None:
        text = json.dumps(result.structured_content, default=str)
    return McpToolResult(text=text[:MAX_RESULT_CHARS], structured=result.structured_content,
                         is_error=bool(result.is_error))


# --- LLM tool names --------------------------------------------------------

def llm_tool_name(connector_name: str, tool_name: str) -> str:
    """The function name an MCP tool is offered to the router LLM under:
    "mcp_<connector>_<tool>", sanitized and cut to 64 characters."""
    raw = f"mcp_{connector_name}_{tool_name}"
    name = re.sub(r"_{2,}", "_", re.sub(r"[^a-zA-Z0-9_-]+", "_", raw)).strip("_")
    return (name or "mcp_tool")[:_TOOL_NAME_MAX]


def llm_tools_for(connectors: List[McpConnector]) -> List[Dict[str, Any]]:
    """The enabled tools of `connectors`, in the function-calling schema the
    router LLM expects - with each tool's real input schema, so the model
    can pass arguments."""
    tools = []
    for connector in connectors:
        for spec in connector.enabled_tool_specs():
            schema = spec.get("input_schema") or {"type": "object", "properties": {}}
            if schema.get("type") != "object":
                schema = {"type": "object", "properties": {}}
            description = spec.get("description") or spec.get("title") or spec.get("name")
            tools.append({
                "type": "function",
                "function": {
                    "name": llm_tool_name(connector.name, spec["name"]),
                    "description": redact_secrets(f"[{connector.name} via MCP] {description}")[:1024],
                    "parameters": schema,
                },
            })
    return tools


def resolve_llm_tool(connectors: List[McpConnector], function_name: str):
    """(connector, tool_name) for a function name from llm_tools_for(), or
    (None, None) if it names no enabled MCP tool."""
    for connector in connectors:
        for spec in connector.enabled_tool_specs():
            if llm_tool_name(connector.name, spec["name"]) == function_name:
                return connector, spec["name"]
    return None, None
