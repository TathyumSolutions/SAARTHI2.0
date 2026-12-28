"""
Sharing sources with colleagues (F05) and database connections (F07),
through the real API. The connection tests that talk to a real database use
TEST_POSTGRES_URL (default postgresql://saarthi:password@localhost:5432/postgres)
and are skipped as CANNOT TEST when no PostgreSQL server is reachable.
"""
from urllib.parse import urlparse

import pytest

from app import db
from app.models.database_connection import DatabaseConnection
from app.models.resource_mapping import ResourceMapping
from app.services import automated_metamind
from app.utils.crypto import decrypt
from tests.world import (app, auth, client, make_api, make_database, make_file,  # noqa: F401
                         make_model, people, postgres_url)

PG = postgres_url()
needs_pg = pytest.mark.skipif(PG is None, reason="CANNOT TEST: no PostgreSQL server (set TEST_POSTGRES_URL)")


@pytest.fixture(autouse=True)
def no_router_refresh(monkeypatch):
    """Saving a connection refreshes every affected user's AI router menu,
    which introspects live databases. Record the refreshes instead."""
    calls = []
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: calls.append(user_id))
    return calls


def _grant(client, auth, admin, user, rtype, rid):
    return client.post("/api/resource-mapping", headers=auth(admin),
                       json={"user_id": user.id, "resource_type": rtype, "resource_id": rid})


def _db_names(client, auth, user):
    return [d["name"] for d in client.get("/api/databases/", headers=auth(user)).json["databases"]]


# ---------------------------------------------------------------- F05
def test_share_a_database_document_api_and_model(client, people, auth):
    admin, bob, asha = people["admin"], people["bob"], people["asha"]
    resources = {"database": make_database(admin).id, "file": make_file(admin).id,
                 "api": make_api(admin).id, "llm": make_model(admin).id}
    for rtype, rid in resources.items():
        assert _grant(client, auth, admin, bob, rtype, rid).status_code == 201, rtype
    for rtype, rid in resources.items():
        assert automated_metamind._visible_resource_ids(bob.id, rtype) == {rid}
        assert automated_metamind._visible_resource_ids(asha.id, rtype) == set()
    assert _db_names(client, auth, bob) == ["Sales DB"]
    assert _db_names(client, auth, asha) == []


def test_revoke_a_grant(client, people, auth):
    admin, bob = people["admin"], people["bob"]
    conn = make_database(admin)
    assert _grant(client, auth, admin, bob, "database", conn.id).status_code == 201
    mapping_id = ResourceMapping.query.filter_by(user_id=bob.id).one().id
    assert _db_names(client, auth, bob) == ["Sales DB"]
    assert client.delete(f"/api/resource-mapping/{mapping_id}", headers=auth(admin)).status_code == 200
    assert _db_names(client, auth, bob) == []
    assert client.get(f"/api/databases/{conn.id}", headers=auth(bob)).status_code == 404
    assert automated_metamind._visible_postgresql_connections(bob.id) == []


def test_chat_only_uses_granted_sources(client, people, auth):
    """The router's database list is built from _visible_postgresql_connections:
    a connection that is not granted never reaches the user's questions."""
    admin, bob = people["admin"], people["bob"]
    shared, private = make_database(admin, "Shared DB"), make_database(admin, "Admin only DB")
    _grant(client, auth, admin, bob, "database", shared.id)
    visible = [c.name for c in automated_metamind._visible_postgresql_connections(bob.id)]
    assert visible == ["Shared DB"]
    assert private.name not in visible


def test_bulk_grant_to_several_users(client, people, auth):
    admin = people["admin"]
    conn = make_database(admin)
    users = [people["asha"], people["bob"], admin]
    r = client.post("/api/resource-mapping/bulk", headers=auth(admin),
                    json={"user_ids": [u.id for u in users], "resources": [{"type": "database", "id": conn.id}]})
    assert r.status_code in (200, 201), r.json
    assert ResourceMapping.query.filter_by(resource_type="database", resource_id=conn.id).count() == 3
    for u in (people["asha"], people["bob"]):
        assert _db_names(client, auth, u) == ["Sales DB"]


def test_admin_of_another_company_cannot_grant(client, people, auth):
    conn = make_database(people["admin"])
    r = _grant(client, auth, people["zed"], people["bob"], "database", conn.id)
    assert r.status_code in (403, 404)
    r = _grant(client, auth, people["zed"], people["olga"], "database", conn.id)
    assert r.status_code in (403, 404)
    assert ResourceMapping.query.count() == 0


def test_normal_user_cannot_grant(client, people, auth):
    conn = make_database(people["asha"])
    r = _grant(client, auth, people["asha"], people["bob"], "database", conn.id)
    assert r.status_code == 403
    assert ResourceMapping.query.count() == 0


# ---------------------------------------------------------------- F07
def _pg_body(name="Lending", password=None, database="postgres"):
    u = urlparse(PG)
    return {"name": name, "type": "PostgreSQL", "host": u.hostname, "port": u.port or 5432,
            "database": database, "username": u.username, "password": password or u.password}


@needs_pg
def test_create_and_test_a_postgresql_connection(client, people, auth):
    asha = people["asha"]
    r = client.post("/api/databases/", json=_pg_body(), headers=auth(asha))
    assert r.status_code == 201, r.json
    db_id = r.json["database"]["id"]
    test = client.post(f"/api/databases/{db_id}/test", headers=auth(asha)).json
    assert test["status"] == "success" and test["error"] is None
    assert _db_names(client, auth, asha) == ["Lending"]


@needs_pg
def test_wrong_password_gives_a_clear_test_failure(client, people, auth, monkeypatch):
    asha = people["asha"]
    r = client.post("/api/databases/test", json=_pg_body(password="not-the-password"), headers=auth(asha))
    assert r.status_code == 200 and r.json["status"] == "failed"
    assert "password authentication failed" in r.json["error"]
    # Saved with the wrong password: the first refresh marks it as an error.
    saved = client.post("/api/databases/", json=_pg_body(password="not-the-password"), headers=auth(asha)).json
    monkeypatch.undo()
    automated_metamind._introspect_visible_databases(asha.id)
    conn = db.session.get(DatabaseConnection, saved["database"]["id"])
    assert conn.status == "error" and "password authentication failed" in conn.error_message


def test_edit_and_delete_a_connection(client, people, auth, no_router_refresh):
    asha, bob = people["asha"], people["bob"]
    conn = make_database(asha)
    _grant(client, auth, people["admin"], bob, "database", conn.id)
    r = client.put(f"/api/databases/{conn.id}", json={"name": "Renamed", "password": "new-secret"}, headers=auth(asha))
    assert r.status_code == 200 and r.json["database"]["name"] == "Renamed"
    row = db.session.get(DatabaseConnection, conn.id)
    assert decrypt(row.password) == "new-secret"
    # Everyone who can see it gets a refreshed router menu.
    assert set(no_router_refresh) >= {asha.id, bob.id}
    assert client.delete(f"/api/databases/{conn.id}", headers=auth(asha)).status_code == 200
    assert db.session.get(DatabaseConnection, conn.id) is None
    assert ResourceMapping.query.filter_by(resource_type="database", resource_id=conn.id).count() == 0


def test_only_creator_or_company_admin_may_edit_or_delete(client, people, auth):
    """Refused as 404 'not found' (the app does not reveal that the
    connection exists), not 403."""
    conn = make_database(people["asha"])
    for who in ("bob", "zed", "olga"):
        assert client.put(f"/api/databases/{conn.id}", json={"name": "x"}, headers=auth(people[who])).status_code == 404
        assert client.delete(f"/api/databases/{conn.id}", headers=auth(people[who])).status_code == 404
    assert db.session.get(DatabaseConnection, conn.id).name == "Sales DB"
    # The company admin may.
    assert client.put(f"/api/databases/{conn.id}", json={"name": "By admin"},
                      headers=auth(people["admin"])).status_code == 200


def test_another_user_cannot_test_your_connection(client, people, auth):
    """A user from another company must not be able to make Saarthi connect
    to your database with your saved password."""
    conn = make_database(people["asha"])
    r = client.post(f"/api/databases/{conn.id}/test", headers=auth(people["olga"]))
    assert r.status_code in (403, 404), f"another company's user got HTTP {r.status_code}: {r.json}"


def test_password_is_not_returned_to_the_browser(client, people, auth):
    conn = make_database(people["asha"])
    for body in (client.get("/api/databases/", headers=auth(people["asha"])).json["databases"][0],
                 client.get(f"/api/databases/{conn.id}", headers=auth(people["asha"])).json["database"]):
        assert body["password"] == "********"
        assert "p" not in [v for k, v in body.items() if k != "password"]
