"""Cases that used to be checked by hand: a very large upload, the Details
popup on a big database, and a real MCP server that is not Saarthi."""
import io
import os
import socket
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

import pytest

from app import db
from app.services import automated_metamind, mcp_client_service, spreadsheet_service
from tests.world import app, auth, client, make_database, people  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------- F10
def test_a_200000_row_upload_is_stored_and_queryable(client, people, auth, monkeypatch):
    """Upload a 200,000-row CSV (~6 MB) through the Data Sources upload:
    every row is stored, the first rows preview, and it stays within time
    and memory limits a normal server has."""
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda *a, **k: None)
    rows = ["loan_id,branch,amount,status"] + [
        f"LN{i:07d},BR{i % 120:04d},{(i * 37) % 500000 + 1000},{'Active' if i % 7 else 'Closed'}"
        for i in range(200_000)]
    data = ("\n".join(rows) + "\n").encode()
    assert len(data) > 6_000_000

    tracemalloc.start()
    started = time.monotonic()
    r = client.post("/api/databases/excel", headers=auth(people["asha"]), content_type="multipart/form-data",
                    data={"name": "Loan book", "file": (io.BytesIO(data), "loan_book.csv")})
    seconds = time.monotonic() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert r.status_code == 201, r.json
    table = spreadsheet_service.get_tables_for_connection(r.json["database"]["id"])[0]
    assert table["row_count"] == 200_000
    assert seconds < 120, f"upload took {seconds:.0f} s"
    assert peak < 1_500_000_000, f"upload used {peak / 1e6:.0f} MB at its peak"


# ---------------------------------------------------------------- F14
def test_details_popup_uses_the_saved_schema_not_a_live_scan(client, people, auth, monkeypatch):
    """The popup used to COUNT(*) and profile every table live, which on a
    big database took minutes. It now shows the schema saved at Process
    time: no connection to the database is made, and 300 tables open fast."""
    import psycopg2
    asha = people["asha"]
    conn = make_database(asha, name="Big warehouse")
    conn.schema_metadata = {
        f"table_{i:03d}": {"description": f"table {i}", "row_count": 10_000_000 + i,
                           "columns": [{"name": f"col_{c}", "data_type": "integer"} for c in range(20)]}
        for i in range(300)}
    conn.status = "processed"
    db.session.commit()

    def no_live_connection(*a, **k):
        raise AssertionError("the Details popup connected to the live database")
    monkeypatch.setattr(psycopg2, "connect", no_live_connection)
    monkeypatch.setattr(automated_metamind.psycopg2, "connect", no_live_connection, raising=False)

    started = time.monotonic()
    r = client.get(f"/api/datasources/database/{conn.id}/metadata", headers=auth(asha))
    seconds = time.monotonic() - started
    assert r.status_code == 200, r.json
    assert "table_299" in str(r.json["metadata"]) and "table_000" in str(r.json["summary"])
    assert seconds < 5, f"Details took {seconds:.1f} s"


# ---------------------------------------------------------------- F59
def _free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def outside_mcp_server(monkeypatch):
    """tests/fixtures/outside_mcp_server.py as its own process on a real port."""
    # The server is on localhost, which the SSRF guard (rightly) blocks.
    monkeypatch.setattr(mcp_client_service, "is_safe_url", lambda url: (True, ""))
    port = _free_port()
    proc = subprocess.Popen([sys.executable, str(ROOT / "tests" / "fixtures" / "outside_mcp_server.py"), str(port)],
                            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    deadline = time.time() + 30
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            if proc.poll() is not None:
                pytest.fail(f"outside MCP server exited: {proc.stdout.read().decode()[-500:]}")
            time.sleep(0.1)
    yield f"http://127.0.0.1:{port}/mcp"
    proc.terminate()
    proc.wait(timeout=10)


def test_an_outside_mcp_server_is_connected_and_its_tool_called(client, people, auth, outside_mcp_server):
    from app.models.mcp_connector import McpConnector
    from app.services.mcp_connector_service import visible_connectors
    asha = people["asha"]
    form = {"name": "FX rates", "server_url": outside_mcp_server, "description": "Exchange rates in INR",
            "auth_type": "API Key", "auth_header": "X-API-Key", "auth_token": "outside-key-123"}

    wrong = client.post("/api/mcp-connectors/test", headers=auth(asha), json={**form, "auth_token": "wrong"})
    assert wrong.status_code >= 400

    tested = client.post("/api/mcp-connectors/test", headers=auth(asha), json=form)
    assert tested.status_code == 200, tested.json
    assert [t["name"] for t in tested.json["tools"]] == ["exchange_rate"]
    assert tested.json["server_info"]["name"] == "fx-rates"

    saved = client.post("/api/mcp-connectors", headers=auth(asha), json=form)
    assert saved.status_code == 201, saved.json
    connector = db.session.get(McpConnector, saved.json["connector"]["id"])
    assert connector.enabled_tools == ["exchange_rate"]

    result = mcp_client_service.call_tool(connector, "exchange_rate", {"currency": "usd"})
    assert result.text == "1 USD = 83.12 INR" and not result.is_error

    # The chat offers the tool to its owner only.
    names = [t["function"]["name"] for t in mcp_client_service.llm_tools_for(visible_connectors(asha.id))]
    assert names and "exchange_rate" in names[0]
    assert visible_connectors(people["olga"].id) == []
