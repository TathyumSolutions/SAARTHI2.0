"""
Entry point for the Saarthi Gateway MCP server process.

    uvicorn app.services.gateway.asgi:app --host 0.0.0.0 --port 5002

It runs next to the Flask web app (docker-compose service `gateway-mcp`)
on the same databases and code, and serves MCP at /mcp. It is a separate
process because the MCP SDK's HTTP transport is ASGI while the web app is
served by gunicorn's threaded WSGI workers.
"""
import os

from app import create_app
from app.services.gateway.mcp_server import build_asgi_app

flask_app = create_app(os.getenv('FLASK_ENV', 'development'))
app = build_asgi_app(flask_app)
