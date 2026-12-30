"""A small MCP server that is not Saarthi, run as its own process by
tests/test_scale_and_outside_services.py: an exchange-rate tool behind an
X-API-Key check, served over Streamable HTTP like a real outside server.

    python tests/fixtures/outside_mcp_server.py PORT
"""
import sys

import uvicorn
from mcp.server.mcpserver import MCPServer

API_KEY = "outside-key-123"
RATES = {"USD": 83.12, "EUR": 90.45}

server = MCPServer(name="fx-rates", version="1.0")


@server.tool()
def exchange_rate(currency: str) -> str:
    """Today's rate of one currency in Indian rupees (INR)."""
    code = currency.strip().upper()
    if code not in RATES:
        return f"No rate for {code}"
    return f"1 {code} = {RATES[code]} INR"


mcp_app = server.streamable_http_app(stateless_http=True, json_response=True)


async def app(scope, receive, send):
    """Refuses any request without the right X-API-Key, like a real server."""
    if scope["type"] == "http":
        headers = dict(scope.get("headers") or [])
        if headers.get(b"x-api-key") != API_KEY.encode():
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"bad key"})
            return
    await mcp_app(scope, receive, send)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
