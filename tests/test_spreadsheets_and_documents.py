"""
Spreadsheets (F10) and documents (F11), through the real API.

Document tests that index into Qdrant use a real Qdrant server
(QDRANT_URL, default http://localhost:6333; `docker compose up -d qdrant`)
with a small fixed embedding instead of the Hugging Face model, so no
download and no AI is needed. They are skipped as CANNOT TEST when Qdrant
cannot be reached.
"""
import io
import os
import uuid

import pandas as pd
import pytest
import requests
from openpyxl import Workbook

from app import db
from app.models.database_connection import DatabaseConnection
from app.models.file_resource import FileResource
from app.services import automated_metamind, spreadsheet_service
from app.services.spreadsheet_header_detection import read_tabular_upload
from tests.world import app, auth, client, people  # noqa: F401

QDRANT_URL = os.getenv("QDRANT_URL", "http://localhost:6333")


def _qdrant_up():
    try:
        return requests.get(QDRANT_URL, timeout=2).ok
    except Exception:
        return False


needs_qdrant = pytest.mark.skipif(not _qdrant_up(), reason=f"CANNOT TEST: no Qdrant server at {QDRANT_URL}")


@pytest.fixture(autouse=True)
def folders(tmp_path, monkeypatch):
    from app.routes import upload_routes
    monkeypatch.setattr(spreadsheet_service, "SPREADSHEET_FOLDER", str(tmp_path / "sheets"))
    monkeypatch.setattr(spreadsheet_service, "MANIFEST_FILE", str(tmp_path / "sheets" / "manifest.json"))
    monkeypatch.setattr(upload_routes, "UPLOAD_FOLDER", str(tmp_path / "uploads"))
    monkeypatch.setattr(automated_metamind, "generate_router_config", lambda user_id, **k: None)


def _xlsx(frames):
    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as w:
        for name, df in frames.items():
            df.to_excel(w, sheet_name=name, index=False)
    return buf.getvalue()


def _upload_sheet(client, headers, data, filename="sales.xlsx", name="Sales"):
    return client.post("/api/databases/excel", headers=headers, content_type="multipart/form-data",
                       data={"name": name, "file": (io.BytesIO(data), filename)})


# ---------------------------------------------------------------- F10
def test_reupload_replaces_the_file_and_keeps_sharing(client, people, auth):
    asha, bob = people["asha"], people["bob"]
    first = _xlsx({"Sheet1": pd.DataFrame({"region": ["North", "South"], "sales": [10, 20]})})
    conn_id = _upload_sheet(client, auth(asha), first).json["database"]["id"]
    client.post("/api/resource-mapping", headers=auth(people["admin"]),
                json={"user_id": bob.id, "resource_type": "database", "resource_id": conn_id})
    second = _xlsx({"Sheet1": pd.DataFrame({"region": ["East", "West", "Central"], "sales": [1, 2, 3]})})
    r = client.put(f"/api/databases/{conn_id}/excel", headers=auth(asha), content_type="multipart/form-data",
                   data={"file": (io.BytesIO(second), "sales_v2.xlsx")})
    assert r.status_code == 200, r.json
    assert DatabaseConnection.query.count() == 1
    tables = spreadsheet_service.get_tables_for_connection(conn_id)
    assert len(tables) == 1 and tables[0]["row_count"] == 3
    preview = client.get(f"/api/databases/{conn_id}/preview", headers=auth(asha)).json
    assert "East" in str(preview) and "North" not in str(preview)
    assert [d["id"] for d in client.get("/api/databases/", headers=auth(bob)).json["databases"]] == [conn_id]


def test_delete_a_spreadsheet(client, people, auth):
    asha = people["asha"]
    conn_id = _upload_sheet(client, auth(asha), _xlsx({"Sheet1": pd.DataFrame({"a": [1, 2]})})).json["database"]["id"]
    assert spreadsheet_service.list_all_tables()
    assert client.delete(f"/api/databases/{conn_id}", headers=auth(asha)).status_code == 200
    assert client.get("/api/databases/", headers=auth(asha)).json["databases"] == []
    assert spreadsheet_service.list_all_tables() == []
    # Nothing left for the AI to answer from.
    assert automated_metamind.introspect_spreadsheets(asha.id) in (None, {}, [])


@pytest.mark.parametrize("encoding", ["utf-16", "cp1252"])
def test_csv_in_utf16_or_windows_1252_is_read_correctly(encoding):
    text = "city,note\nZürich,Café crème\nSão Paulo,Größe\n"
    sheets, _ = read_tabular_upload(text.encode(encoding), "cities.csv")
    df = sheets[None]
    assert list(df.columns) == ["city", "note"]
    assert df["city"].tolist() == ["Zürich", "São Paulo"]
    assert df["note"].tolist() == ["Café crème", "Größe"]


def test_merged_header_cells_and_empty_sheet(client, people, auth):
    wb = Workbook()
    ws = wb.active
    ws.title = "Branches"
    ws.append(["Branch", "Q1 sales", None])
    ws.merge_cells("B1:C1")
    ws.append(["Pune", 10, 12])
    ws.append(["Delhi", 20, 22])
    wb.create_sheet("Empty")
    buf = io.BytesIO()
    wb.save(buf)
    r = _upload_sheet(client, auth(people["asha"]), buf.getvalue(), "branches.xlsx")
    assert r.status_code == 201, r.json
    names = [d["name"] for d in r.json["databases"]]
    assert len(names) == 1, f"the empty sheet should be skipped, got {names}"
    table = spreadsheet_service.get_tables_for_connection(r.json["database"]["id"])[0]
    assert table["row_count"] == 2


def test_password_protected_workbook_gives_a_clear_message(client, people, auth):
    from msoffcrypto.format.ooxml import OOXMLFile
    plain = io.BytesIO(_xlsx({"Sheet1": pd.DataFrame({"a": [1]})}))
    locked = io.BytesIO()
    office = OOXMLFile(plain)
    office.encrypt("secret", locked)
    r = _upload_sheet(client, auth(people["asha"]), locked.getvalue(), "locked.xlsx")
    assert r.status_code == 400, f"HTTP {r.status_code}: {r.json}"
    assert "password" in r.json["error"].lower()


# ---------------------------------------------------------------- F11
def _docx(text):
    from docx import Document
    buf = io.BytesIO()
    doc = Document()
    for para in text.split("\n"):
        doc.add_paragraph(para)
    doc.save(buf)
    return buf.getvalue()


def _pdf(text):
    pymupdf = pytest.importorskip("pymupdf", reason="CANNOT TEST: pymupdf not installed")
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    return doc.tobytes()


def _upload_doc(client, headers, data, filename):
    return client.post("/api/upload/unstructured", headers=headers, content_type="multipart/form-data",
                       data={"file_type": "documents", "files": [(io.BytesIO(data), filename)]})


@pytest.fixture
def qdrant(monkeypatch):
    """Point document processing at the test Qdrant, in a fresh collection,
    with a small fixed embedding instead of the Hugging Face model."""
    from langchain_core.embeddings import DeterministicFakeEmbedding
    from qdrant_client import QdrantClient
    from qdrant_client.http import models as qm
    from app.routes import datasource_routes
    service = datasource_routes.llm_service
    collection = f"saarthi_test_{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(service, "qdrant_url", QDRANT_URL)
    monkeypatch.setattr(service, "collection_name", collection)
    monkeypatch.setattr(service, "embeddings_model", DeterministicFakeEmbedding(size=32))
    monkeypatch.setattr(service, "_summarize_document_topics", lambda docs: "Refund policy")
    client = QdrantClient(url=QDRANT_URL)

    def pieces(code):
        if not client.collection_exists(collection):
            return 0
        flt = qm.Filter(must=[qm.FieldCondition(key="metadata.document_code", match=qm.MatchValue(value=code))])
        return client.count(collection, count_filter=flt, exact=True).count
    yield pieces
    if client.collection_exists(collection):
        client.delete_collection(collection)


POLICY = "Refund policy\nCustomers may return goods within 30 days for a full refund."


@needs_qdrant
@pytest.mark.parametrize("filename, maker", [("policy.docx", _docx), ("policy.pdf", _pdf)])
def test_upload_and_process_a_pdf_or_word_file(client, people, auth, qdrant, filename, maker):
    asha = people["asha"]
    r = _upload_doc(client, auth(asha), maker(POLICY), filename)
    assert r.status_code == 200, r.json
    code = r.json["files"][0]["document_code"]
    p = client.post(f"/api/datasources/unstructured/{code}/process", headers=auth(asha))
    assert p.status_code == 200, p.json
    assert FileResource.query.filter_by(document_code=code).one().status == "processed"
    assert qdrant(code) >= 1


@needs_qdrant
def test_delete_removes_the_indexed_pieces(client, people, auth, qdrant):
    asha = people["asha"]
    code = _upload_doc(client, auth(asha), _docx(POLICY), "policy.docx").json["files"][0]["document_code"]
    client.post(f"/api/datasources/unstructured/{code}/process", headers=auth(asha))
    assert qdrant(code) >= 1
    assert client.delete(f"/api/datasources/unstructured/{code}", headers=auth(asha)).status_code == 200
    assert qdrant(code) == 0
    assert FileResource.query.filter_by(document_code=code).first() is None


@needs_qdrant
def test_reprocess_replaces_old_pieces(client, people, auth, qdrant):
    asha = people["asha"]
    code = _upload_doc(client, auth(asha), _docx(POLICY), "policy.docx").json["files"][0]["document_code"]
    client.post(f"/api/datasources/unstructured/{code}/process", headers=auth(asha))
    once = qdrant(code)
    client.post(f"/api/datasources/unstructured/{code}/process", headers=auth(asha))
    assert qdrant(code) == once, f"re-processing left duplicate pieces: {once} before, {qdrant(code)} after"


def test_unsupported_type_and_size_limit_are_refused(client, people, auth, app):
    asha = people["asha"]
    r = _upload_doc(client, auth(asha), b"MZ\x90\x00binary", "tool.exe")
    assert r.status_code == 400 and "not allowed" in r.json["error"]
    app.config["MAX_CONTENT_LENGTH"] = 2000
    r = _upload_doc(client, auth(asha), b"x" * 5000, "big.txt")
    assert r.status_code == 413
    assert FileResource.query.count() == 0


def test_view_and_download_only_with_permission(client, people, auth):
    asha, bob, olga = people["asha"], people["bob"], people["olga"]
    code = _upload_doc(client, auth(asha), b"Refund policy: 30 days.", "policy.txt").json["files"][0]["document_code"]
    for path in (f"/api/files/view/{code}", f"/api/files/download/{code}"):
        assert client.get(path, headers=auth(asha)).status_code == 200
        assert client.get(path, headers=auth(bob)).status_code == 403
        assert client.get(path, headers=auth(olga)).status_code == 403
    file_id = FileResource.query.filter_by(document_code=code).one().id
    client.post("/api/resource-mapping", headers=auth(people["admin"]),
                json={"user_id": bob.id, "resource_type": "file", "resource_id": file_id})
    assert client.get(f"/api/files/download/{code}", headers=auth(bob)).status_code == 200
