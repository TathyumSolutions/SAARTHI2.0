"""
Build Warehouse (F47), through the real API. The discovered source tables
are given directly (no live database or AI is needed to describe them).
"""
import os
import py_compile

import pytest

from app.services import warehouse_generator
from urllib.parse import urlparse

from app import db
from tests.world import app, auth, client, make_database, people, postgres_url  # noqa: F401

PG = postgres_url()

LOANS = {"loans": {"source_type": "DB", "description": "Loan accounts", "row_count": 3,
                   "columns": [{"name": "loan_id", "data_type": "integer"},
                               {"name": "amount", "data_type": "numeric"}]}}


@pytest.fixture(autouse=True)
def discovered(monkeypatch):
    monkeypatch.setattr(warehouse_generator, "_load_metamind_tables", lambda user_id: LOANS)


def _target(owner, password="target-secret"):
    conn = make_database(owner, name="Warehouse", database="dwh", config={"role": "warehouse_target"})
    conn.password = password
    from app import db
    db.session.commit()
    return conn


def _generate(client, headers, target_id, tables=("loans",)):
    return client.post("/api/warehouse/generate", headers=headers,
                       json={"target_connection_id": target_id, "selected_tables": list(tables),
                             "schema_generator": True, "full_load": True})


def test_script_generation(client, people, auth, tmp_path):
    asha = people["asha"]
    target = _target(asha)
    listed = client.get("/api/warehouse/tables", headers=auth(asha)).json["tables"]
    assert [t["name"] for t in listed] == ["loans"]
    r = _generate(client, auth(asha), target.id)
    assert r.status_code == 200, r.data[:300]
    script = r.data.decode()
    path = tmp_path / "etl.py"
    path.write_text(script)
    py_compile.compile(str(path), doraise=True)           # valid Python
    assert "loans" in script and "CREATE TABLE" in script.upper()
    assert _generate(client, auth(asha), target.id, tables=()).status_code == 400


def test_another_user_cannot_generate_with_your_warehouse_target(client, people, auth):
    """The generated script carries the target database's password in plain
    text, so using someone else's target id must be refused."""
    target = _target(people["asha"], password="acme-dwh-password")
    r = _generate(client, auth(people["olga"]), target.id)
    assert r.status_code in (403, 404), \
        f"HTTP {r.status_code}; script holds ACME's password: {b'acme-dwh-password' in r.data}"


def test_execution_is_safe(client, people, auth, tmp_path):
    """Expected: only a generated script runs, only on the warehouse target,
    after the user confirms. Before the 30 Dec 2026 fix any signed-in user could send any Python
    text and the server ran it."""
    marker = tmp_path / "ran.txt"
    script = f"open({str(marker)!r}, 'w').write('arbitrary code ran on the server')\n"
    r = client.post("/api/warehouse/execute-script", headers=auth(people["olga"]), json={"script": script})
    assert not marker.exists(), f"a normal user's own script ran on the server (HTTP {r.status_code})"
    assert r.status_code in (400, 403)


def test_only_an_unchanged_generated_script_can_be_executed(client, people, auth, monkeypatch):
    """A script Saarthi generated carries a signature for its user; a changed
    copy, or the same script sent by someone else, is refused."""
    from app.routes import warehouse_routes
    ran = []
    monkeypatch.setattr(warehouse_routes, "execute_script",
                        lambda text: ran.append(text) or {"exit_code": 0, "timed_out": False, "stdout": "", "stderr": ""})
    asha = people["asha"]
    r = _generate(client, auth(asha), _target(asha).id)
    assert r.status_code == 200, r.data[:300]
    script = r.data.decode("utf-8")
    assert script.rstrip().splitlines()[-1].startswith(warehouse_routes.SIGNATURE_PREFIX)
    edited = script.replace("import", "import os  #", 1)
    for who, text in (("asha", edited), ("bob", script), ("olga", script)):
        r = client.post("/api/warehouse/execute-script", headers=auth(people[who]), json={"script": text})
        assert r.status_code == 400 and "unchanged script" in r.json["error"], (who, r.status_code)
    assert ran == []
    r = client.post("/api/warehouse/execute-script", headers=auth(asha), json={"script": script.replace("\n", "\r\n")})
    assert r.status_code == 200, r.json
    assert len(ran) == 1


def test_table_groups_mapping_and_history(client, people, auth):
    asha = people["asha"]
    target = _target(asha)
    h = auth(asha)
    groups = {"fact_loans": {"source_tables": ["loans"], "joins": []}}
    r = client.post("/api/warehouse/table-groups", headers=h, json={"target_connection_id": target.id, "groups": groups})
    assert r.status_code == 200, r.json
    saved = client.get(f"/api/warehouse/table-groups?target_connection_id={target.id}", headers=h).json
    assert "fact_loans" in saved["groups"]
    r = client.post(f"/api/warehouse/mapping/fact_loans?target_connection_id={target.id}", headers=h,
                    json={"target_connection_id": target.id,
                          "columns": [{"source_table": "loans", "source_name": "amount", "target_name": "loan_amount",
                                       "include": True}]})
    assert r.status_code == 200, r.json
    mapping = client.get(f"/api/warehouse/mapping/fact_loans?target_connection_id={target.id}", headers=h).json
    amount = [c for c in mapping["columns"] if c["source_name"] == "amount"][0]
    assert amount["target_name"] == "loan_amount"


@pytest.mark.skipif(PG is None, reason="CANNOT TEST: no PostgreSQL server (set TEST_POSTGRES_URL)")
def test_load_history_is_listed(client, people, auth):
    """History reads the warehouse target database's load log."""
    u = urlparse(PG)
    target = _target(people["asha"], password=u.password)
    target.host, target.port, target.username, target.database = u.hostname, u.port or 5432, u.username, "postgres"
    db.session.commit()
    r = client.get(f"/api/warehouse/history?target_connection_id={target.id}", headers=auth(people["asha"]))
    assert r.status_code == 200, r.json
    assert r.json["target_connection_id"] == target.id and isinstance(r.json["history"], list)
