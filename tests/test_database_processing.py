"""
The Process button for database connections (F08) and unsupported database
types (F09). Uses a small throw-away database on the test PostgreSQL server
(TEST_POSTGRES_URL); the AI that writes descriptions is replaced by a fixed
answer, so no model is needed. Skipped as CANNOT TEST without PostgreSQL.
"""
import uuid
from types import SimpleNamespace
from urllib.parse import urlparse

import psycopg2
import pytest

from app import db
from app.models.database_connection import DatabaseConnection
from app.services import automated_metamind, column_intelligence
from tests.world import app, auth, client, make_database, people, postgres_url  # noqa: F401

PG = postgres_url()
needs_pg = pytest.mark.skipif(PG is None, reason="CANNOT TEST: no PostgreSQL server (set TEST_POSTGRES_URL)")
TABLE_DESCRIPTION = "Loan accounts with the amount lent and whether each loan is non-performing."


class _admin_conn:
    """`with _admin_conn(db) as cur:` - an autocommit cursor, closed after."""
    def __init__(self, dbname="postgres"):
        u = urlparse(PG)
        self.conn = psycopg2.connect(host=u.hostname, port=u.port or 5432, user=u.username,
                                     password=u.password, dbname=dbname)
        self.conn.autocommit = True

    def __enter__(self):
        return self.conn.cursor()

    def __exit__(self, *exc):
        self.conn.close()


@pytest.fixture
def loans_db():
    """A database with one uncommented table `loans`, and a read-only login."""
    name = f"saarthi_t_{uuid.uuid4().hex[:8]}"
    ro_user = f"ro_{uuid.uuid4().hex[:8]}"
    with _admin_conn() as cur:
        cur.execute(f'CREATE DATABASE "{name}"')
        cur.execute(f"CREATE ROLE {ro_user} LOGIN PASSWORD 'ro-pass'")
    with _admin_conn(name) as cur:
        cur.execute("CREATE TABLE loans (loan_id int primary key, amount numeric, npa_flag boolean)")
        cur.execute("INSERT INTO loans VALUES (1, 1000, false), (2, 2500, true), (3, 400, false)")
        cur.execute(f"GRANT CONNECT ON DATABASE \"{name}\" TO {ro_user}")
        cur.execute(f"GRANT SELECT ON loans TO {ro_user}")
    yield SimpleNamespace(name=name, ro_user=ro_user)
    with _admin_conn() as cur:
        cur.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        cur.execute(f"DROP ROLE IF EXISTS {ro_user}")


@pytest.fixture
def fake_ai(monkeypatch):
    calls = []

    def table_description(llm, messages, **kwargs):
        calls.append(kwargs.get("purpose"))
        return SimpleNamespace(content=TABLE_DESCRIPTION)

    def column_meanings(table_name, columns, sample_rows, **kwargs):
        calls.append("columns")
        return {"columns": {"npa_flag": {"meaning": "True when the loan is non-performing"}}}

    monkeypatch.setattr(automated_metamind, "tracked_invoke", table_description)
    monkeypatch.setattr(column_intelligence, "enrich_table_semantics", column_meanings)
    return calls


def _connection(owner, loans_db, read_only=False):
    u = urlparse(PG)
    conn = DatabaseConnection(
        name="Loans", type="PostgreSQL", host=u.hostname, port=u.port or 5432, database=loans_db.name,
        username=loans_db.ro_user if read_only else u.username,
        password="ro-pass" if read_only else u.password,
        company_code=owner.company_code, created_by_user_id=owner.id, status="connected")
    db.session.add(conn)
    db.session.commit()
    return conn


def _table_comment(loans_db):
    with _admin_conn(loans_db.name) as cur:
        cur.execute("SELECT obj_description('loans'::regclass, 'pg_class')")
        return cur.fetchone()[0]


@needs_pg
def test_process_writes_descriptions(client, people, auth, loans_db, fake_ai):
    conn = _connection(people["asha"], loans_db)
    r = client.post(f"/api/databases/{conn.id}/process", headers=auth(people["asha"]))
    assert r.status_code == 200, r.json
    assert _table_comment(loans_db) == TABLE_DESCRIPTION
    row = db.session.get(DatabaseConnection, conn.id)
    assert row.status == "processed"
    assert row.schema_metadata["loans"]["description"] == TABLE_DESCRIPTION
    assert "npa_flag" in str(row.config.get("column_semantics"))


@needs_pg
def test_read_only_database_is_skipped_gracefully(client, people, auth, loans_db, fake_ai):
    conn = _connection(people["asha"], loans_db, read_only=True)
    r = client.post(f"/api/databases/{conn.id}/process", headers=auth(people["asha"]))
    assert r.status_code == 200, r.json
    assert _table_comment(loans_db) is None          # COMMENT was not allowed: skipped
    row = db.session.get(DatabaseConnection, conn.id)
    assert row.status == "processed"
    assert "loans" in row.schema_metadata             # the tables are still described
    assert "npa_flag" in str(row.config.get("column_semantics"))


@needs_pg
def test_unreachable_database_returns_502_and_is_not_processed(client, people, auth, loans_db, fake_ai):
    conn = _connection(people["asha"], loans_db)
    conn.password = "wrong-password"
    db.session.commit()
    r = client.post(f"/api/databases/{conn.id}/process", headers=auth(people["asha"]))
    assert r.status_code == 502
    assert "password authentication failed" in r.json["message"]
    assert db.session.get(DatabaseConnection, conn.id).status == "error"


@needs_pg
def test_ai_error_does_not_mark_the_connection_processed(client, people, auth, loans_db, monkeypatch):
    """Expected (Test Cases): an AI error gives HTTP 502 and the status is not
    'processed'. Before the 30 Dec 2026 fix both AI steps were best-effort: their errors were
    swallowed and the connection was still marked processed."""
    def broken(*a, **k):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(automated_metamind, "tracked_invoke", broken)
    monkeypatch.setattr(column_intelligence, "_default_llm_invoke", broken)
    conn = _connection(people["asha"], loans_db)
    r = client.post(f"/api/databases/{conn.id}/process", headers=auth(people["asha"]))
    status = db.session.get(DatabaseConnection, conn.id).status
    assert (r.status_code, status) != (200, "processed"), \
        "AI failed on every table, but Process answered HTTP 200 and marked the connection 'processed'"


def test_all_users_with_access_get_refreshed(client, people, auth, monkeypatch):
    refreshed = []
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: refreshed.append(user_id))
    monkeypatch.setattr(automated_metamind, "enrich_table_descriptions_with_llm", lambda *a, **k: 0)
    monkeypatch.setattr(automated_metamind, "enrich_db_column_semantics", lambda *a, **k: 0)
    admin = people["admin"]
    conn = make_database(admin)
    for who in ("asha", "bob"):
        client.post("/api/resource-mapping", headers=auth(admin),
                    json={"user_id": people[who].id, "resource_type": "database", "resource_id": conn.id})
    assert client.post(f"/api/databases/{conn.id}/process", headers=auth(admin)).status_code == 200
    assert set(refreshed) == {admin.id, people["asha"].id, people["bob"].id}


# ---------------------------------------------------------------- F09
def test_unsupported_database_type_tells_the_user(client, people, auth, monkeypatch):
    """Only PostgreSQL connections are queried. Until the 30 Dec 2026 fix a
    MySQL connection was saved and 'processed' without telling the user it
    would never be used for answers."""
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: None)
    conn = make_database(people["asha"], name="Shop MySQL", type="MySQL", database="shop")
    r = client.post(f"/api/databases/{conn.id}/process", headers=auth(people["asha"]))
    told = r.status_code >= 400 or "cannot" in (r.json.get("message") or "").lower() \
        or "not supported" in (r.json.get("message") or "").lower()
    assert told, f"MySQL connection processed silently: HTTP {r.status_code} {r.json}"
