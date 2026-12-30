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
    # A colleague who did not create it is refused; another company's user
    # does not even find it - APIs belong to the creator's company.
    assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["bob"])).status_code == 403
    assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["olga"])).status_code == 404
    assert ApiConnector.query.count() == 1
    assert client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["admin"])).status_code == 200


def test_admin_of_another_company_cannot_delete_your_api(client, people, auth):
    """Any admin passes the delete check - of any company."""
    make_api(people["asha"])
    r = client.delete("/api_connectors/delete_tool/rates_api", headers=auth(people["zed"]))
    assert r.status_code in (403, 404), f"OTHER company's admin deleted ACME's API (HTTP {r.status_code})"
    assert ApiConnector.query.count() == 1


def test_another_user_cannot_overwrite_your_api_by_reusing_its_name(client, people, auth):
    """Saving a tool with an existing name used to update that tool without
    checking who owns it, so a user from another company could repoint your
    API (and its stored token) at their own server. Names now belong to the
    creator's company: the other company gets its own API instead."""
    make_api(people["asha"])
    r = client.post("/api_connectors/save_tool", headers=auth(people["olga"]),
                    json=_tool(base="https://attacker.example.net", token=""))
    assert r.status_code in (200, 403, 404), r.json
    tool = ApiConnector.query.filter_by(company_code=people["asha"].company_code).one()
    assert tool.base_url == "https://api.example.com", f"base URL changed to {tool.base_url} by another company's user"
    if r.status_code == 200:
        theirs = ApiConnector.query.filter_by(company_code=people["olga"].company_code).one()
        assert theirs.created_by_user_id == people["olga"].id


def test_a_colleague_cannot_overwrite_your_api_but_an_admin_can(client, people, auth):
    make_api(people["asha"])
    r = client.post("/api_connectors/save_tool", headers=auth(people["bob"]),
                    json={**_tool(), "apiDescription": "changed by bob"})
    assert r.status_code == 403 and "already exists" in r.json["message"]
    assert ApiConnector.query.one().api_description == "Interest rates"
    r = client.post("/api_connectors/save_tool", headers=auth(people["admin"]),
                    json={**_tool(), "apiDescription": "changed by the admin"})
    assert r.status_code == 200, r.json
    assert ApiConnector.query.one().api_description == "changed by the admin"


def test_two_companies_can_use_the_same_api_name(client, people, auth):
    for who in ("asha", "olga"):
        r = client.post("/api_connectors/save_tool", headers=auth(people[who]), json=_tool())
        assert r.status_code == 200, r.json
    rows = ApiConnector.query.order_by(ApiConnector.id).all()
    assert [(t.company_code, t.created_by_user_id) for t in rows] == \
        [(people["asha"].company_code, people["asha"].id), (people["olga"].company_code, people["olga"].id)]
    # The same company still cannot have two APIs with one name.
    import sqlalchemy
    from app import db
    with pytest.raises(sqlalchemy.exc.IntegrityError):
        make_api(people["bob"])
    db.session.rollback()


def test_chat_only_offers_and_calls_your_companys_api(app, people):
    """The chat's API tools are the user's own and granted APIs - never an
    API of another company, even one with the same name."""
    from app.services import api_services
    mine = make_api(people["asha"])
    theirs = make_api(people["olga"])
    assert [t.id for t in api_services.visible_api_tools(people["asha"].id)] == [mine.id]
    assert [t.id for t in api_services.visible_api_tools(people["olga"].id)] == [theirs.id]
    assert api_services.visible_api_tools(people["bob"].id) == []      # same company, not granted
    assert api_services.visible_api_tools(None) == []
    names = [t["function"]["name"] for t in api_services.fetch_and_translate_tools(user_id=people["bob"].id)]
    assert "rates_api" not in names


def test_process_an_api_by_its_owner_or_a_granted_colleague(client, people, auth, monkeypatch):
    refreshed = []
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: refreshed.append(user_id))
    from app import db
    from app.models.resource_mapping import ResourceMapping
    asha, bob = people["asha"], people["bob"]
    api = make_api(asha)
    assert client.post("/api_connectors/tools/rates_api/process", headers=auth(asha)).status_code == 200
    assert asha.id in refreshed
    assert client.post("/api_connectors/tools/rates_api/process", headers=auth(bob)).status_code == 404
    db.session.add(ResourceMapping(user_id=bob.id, resource_type="api", resource_id=api.id,
                                   company_code=asha.company_code, granted_by_user_id=people["admin"].id))
    db.session.commit()
    assert client.post("/api_connectors/tools/rates_api/process", headers=auth(bob)).status_code == 200
    assert client.post("/api_connectors/tools/rates_api/process", headers=auth(people["olga"])).status_code == 404
