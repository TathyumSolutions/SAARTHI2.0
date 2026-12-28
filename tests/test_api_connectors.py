"""
REST API connectors (F12), through the real API. Outside calls go to a
small HTTP server on this machine started by the test (the address guard is
told to allow it), so nothing reaches the internet.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cryptography.fernet import Fernet

from app.models.api_connector import ApiConnector
from app.routes import api_routes
from app.services import automated_metamind
from app.utils import crypto
from tests.world import app, auth, client, make_api, people  # noqa: F401


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: None)
    monkeypatch.setattr(crypto, "_fernet", Fernet(Fernet.generate_key()))
    # The example API hosts resolve to a public address without needing DNS.
    from app.utils import network_guard
    real_lookup = network_guard.socket.getaddrinfo
    public = {"api.example.com", "attacker.example.net"}
    monkeypatch.setattr(network_guard.socket, "getaddrinfo",
                        lambda host, *a, **k: [(2, 1, 6, "", ("93.184.215.14", 0))] if host in public
                        else real_lookup(host, *a, **k))


@pytest.fixture
def rates_server(monkeypatch):
    """A local API that answers {"rate": 8.57} and records the headers it got."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(dict(self.headers))
            body = json.dumps({"rate": 8.57}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # The real guard refuses 127.0.0.1 (see test_internal_addresses_are_blocked);
    # this test server is the one exception.
    real_guard = api_routes.is_safe_url
    base = f"http://127.0.0.1:{server.server_port}"
    monkeypatch.setattr(api_routes, "is_safe_url",
                        lambda url: (True, "") if url.startswith(base) else real_guard(url))
    yield base, seen
    server.shutdown()


def _tool(base="https://api.example.com", name="rates_api", token="tok-123"):
    return {"integrationName": name, "baseUrl": base, "endpoint": "/rates", "method": "GET",
            "authType": "Bearer Token", "apiToken": token, "apiDescription": "Interest rates by year"}


def test_register_test_and_delete_a_rest_api(client, people, auth, rates_server):
    base, seen = rates_server
    asha = people["asha"]
    r = client.post("/api_connectors/test_connection", json=_tool(base), headers=auth(asha))
    assert r.json["status"] == "success" and r.json["code"] == 200
    assert seen[-1]["Authorization"] == "Bearer tok-123"
    assert client.post("/api_connectors/save_tool", json=_tool(base), headers=auth(asha)).json["status"] == "success"
    tools = client.get("/api_connectors/get_tools", headers=auth(asha)).json
    assert "rates_api" in json.dumps(tools)
    assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(asha)).status_code == 200
    assert ApiConnector.query.count() == 0


def test_token_is_encrypted_at_rest(client, people, auth):
    client.post("/api_connectors/save_tool", json=_tool(token="very-secret-token"), headers=auth(people["asha"]))
    stored = ApiConnector.query.one().api_token
    assert stored and "very-secret-token" not in stored
    assert crypto.decrypt(stored) == "very-secret-token"
    # Not sent back to the browser either.
    listed = json.dumps(client.get("/api_connectors/get_tools", headers=auth(people["asha"])).json)
    assert "very-secret-token" not in listed and stored not in listed


@pytest.mark.parametrize("base", [
    "http://localhost:8080", "http://127.0.0.1", "http://10.0.0.5", "http://192.168.1.1",
    "http://169.254.169.254/latest/meta-data", "http://metadata.google.internal", "http://[::1]",
])
def test_internal_addresses_are_blocked(client, people, auth, base):
    for path in ("/api_connectors/test_connection", "/api_connectors/save_tool"):
        r = client.post(path, json=_tool(base), headers=auth(people["asha"]))
        assert r.status_code == 400, f"{path} accepted {base}"
    assert ApiConnector.query.count() == 0


def test_only_the_owner_or_company_admin_can_delete(client, people, auth):
    make_api(people["asha"])
    for who in ("bob", "olga"):
        assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people[who])).status_code == 403
    assert ApiConnector.query.count() == 1
    assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["admin"])).status_code == 200


def test_admin_of_another_company_cannot_delete_your_api(client, people, auth):
    """Any admin passes the delete check - of any company."""
    make_api(people["asha"])
    r = client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["zed"]))
    assert r.status_code in (403, 404), f"OTHER company's admin deleted ACME's API (HTTP {r.status_code})"
    assert ApiConnector.query.count() == 1


def test_another_user_cannot_overwrite_your_api_by_reusing_its_name(client, people, auth):
    """Saving a tool with an existing name updates that tool - without
    checking who owns it. A user from another company can repoint your API
    (and its stored token) at their own server."""
    make_api(people["asha"])
    r = client.post("/api_connectors/save_tool", headers=auth(people["olga"]),
                    json=_tool(base="https://attacker.example.net", token=""))
    assert r.status_code in (200, 403, 404), r.json
    tool = ApiConnector.query.one()
    assert tool.base_url == "https://api.example.com", f"base URL changed to {tool.base_url} by another company's user"
