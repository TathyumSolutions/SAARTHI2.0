"""
Saarthi Gateway - Saarthi as a service for outside systems, over a REST
API (/api/v1/*) and an MCP server (/mcp), managed under Settings > Saarthi
Gateway. See docs/SAARTHI_GATEWAY_DESIGN.md.

  keys.py        API keys: create, verify, revoke
  service.py     the operations both protocols expose
  mcp_server.py  the MCP server (official MCP Python SDK)
  asgi.py        entry point of the MCP server process
"""
