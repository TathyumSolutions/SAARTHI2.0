"""
Tests for the Files page's ZIP / SharePoint imports and the type-detecting
Process dispatcher (app/services/file_type_detection.py,
file_import_service.py, file_processing_service.py, sharepoint_service.py):

  1. Content-based detection picks the RAG or Excel engine, also for
     mislabeled files, and refuses unsupported content.
  2. A ZIP is extracted safely into one Files row per supported file;
     unsupported, nested, hidden and path-traversal entries are handled.
  3. Process sends documents to the RAG engine and spreadsheets to the
     Excel engine (reusing its connections on re-process), and spreadsheet
     rows never count as RAG documents.
  4. SharePoint import downloads the chosen files into Files rows, and the
     sign-in callback only accepts a state it issued.
"""
import io
import zipfile
from unittest.mock import patch

import pytest
from flask_jwt_extended import create_access_token

from app import create_app, db, limiter
from app.models.database_connection import DatabaseConnection
from app.models.file_resource import FileResource, SPREADSHEET_FILE_TYPE
from app.models.user import User
from app.services import spreadsheet_service
from app.services.file_type_detection import ENGINE_EXCEL, ENGINE_RAG, detect

CSV = b"region,sales\nNorth,10\nSouth,20\n"
TXT = b"The refund policy allows returns within 30 days."
PDF = b"%PDF-1.4\n%fake\n"


def _xlsx_bytes():
    import pandas as pd
    buf = io.BytesIO()
    pd.DataFrame({'plant': ['A', 'B'], 'output': [5, 7]}).to_excel(buf, index=False)
    return buf.getvalue()


def _docx_bytes():
    from docx import Document
    buf = io.BytesIO()
    doc = Document()
    doc.add_paragraph('Quality policy')
    doc.save(buf)
    return buf.getvalue()


def _zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries:
            zf.writestr(name, data)
    buf.seek(0)
    return buf


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = create_app('testing')
    limiter.enabled = False
    monkeypatch.setattr(spreadsheet_service, "SPREADSHEET_FOLDER", str(tmp_path / "sheets"))
    monkeypatch.setattr(spreadsheet_service, "MANIFEST_FILE", str(tmp_path / "sheets" / "manifest.json"))
    from app.routes import upload_routes
    monkeypatch.setattr(upload_routes, "UPLOAD_FOLDER", str(tmp_path / "uploads"))

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()
    limiter.enabled = True


@pytest.fixture
def client(app):
    return app.test_client()


def _user(email='alice@example.com'):
    user = User(name=email.split('@')[0], email=email, password_hash='x', role='admin', status='active')
    db.session.add(user)
    db.session.commit()
    return user


def _headers(user):
    return {'Authorization': f'Bearer {create_access_token(identity=str(user.id))}'}


def _upload_zip(client, user, archive, name='bundle.zip'):
    return client.post('/api/upload/zip', data={'files': [(archive, name)]},
                       headers=_headers(user), content_type='multipart/form-data')


# --- 1. detection -------------------------------------------------------

@pytest.mark.parametrize('name,data,engine,ext', [
    ('notes.txt', TXT, ENGINE_RAG, 'txt'),
    ('report.pdf', PDF, ENGINE_RAG, 'pdf'),
    ('sales.csv', CSV, ENGINE_EXCEL, 'csv'),
    # Mislabeled: content wins.
    ('looks_like_text.txt', PDF, ENGINE_RAG, 'pdf'),
])
def test_detection_by_content(tmp_path, name, data, engine, ext):
    path = tmp_path / name
    path.write_bytes(data)
    d = detect(str(path))
    assert (d.engine, d.extension) == (engine, ext)


@pytest.mark.parametrize('name', ['photo.png', 'clip.mp4', 'voice.mp3', 'mail.eml'])
def test_media_and_email_go_to_the_rag_engine(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b'\x00\x01binary')
    d = detect(str(path))
    assert d.engine == ENGINE_RAG and d.file_type in ('images', 'videos', 'audio', 'emails')


def test_detection_tells_word_from_excel_inside_ooxml(tmp_path):
    xlsx_named_docx = tmp_path / 'actually_excel.docx'
    xlsx_named_docx.write_bytes(_xlsx_bytes())
    docx = tmp_path / 'policy.docx'
    docx.write_bytes(_docx_bytes())
    assert detect(str(xlsx_named_docx)).engine == ENGINE_EXCEL
    assert detect(str(docx)).engine == ENGINE_RAG


def test_detection_refuses_unsupported_content(tmp_path):
    binary = tmp_path / 'blob.csv'
    binary.write_bytes(b'\x00\x01\x02\xff' * 10)
    plain_zip = tmp_path / 'archive.docx'
    plain_zip.write_bytes(_zip([('a.txt', 'x')]).getvalue())
    assert not detect(str(binary)).supported
    assert not detect(str(plain_zip)).supported


# --- 2. ZIP import ------------------------------------------------------

def test_zip_extracts_supported_files_and_reports_the_rest(client):
    alice = _user()
    archive = _zip([
        ('docs/policy.txt', TXT),
        ('data/sales.csv', CSV),
        ('data/plants.xlsx', _xlsx_bytes()),
        ('tools/setup.exe', b'MZ\x00\x01'),
        ('media/photo.png', b'\x89PNG\r\n\x1a\n'),
        ('inner.zip', b'PK'),
        ('__MACOSX/._policy.txt', b'junk'),
        ('.hidden.txt', TXT),
        ('../../escape.txt', TXT),
    ])
    res = _upload_zip(client, alice, archive)
    assert res.status_code == 200, res.json

    rows = {f['file_name']: f for f in res.json['files']}
    assert set(rows) == {'policy.txt', 'sales.csv', 'plants.xlsx', 'photo.png', 'escape.txt'}
    assert rows['photo.png']['file_type'] == 'images'
    assert rows['sales.csv']['file_type'] == SPREADSHEET_FILE_TYPE
    assert rows['policy.txt']['file_type'] == 'documents'
    assert all(f['source'] == 'zip' and f['status'] == 'uploaded' for f in rows.values())
    assert rows['policy.txt']['source_ref'] == 'bundle.zip/docs/policy.txt'

    skipped = {s['name'] for s in res.json['skipped']}
    assert skipped == {'tools/setup.exe', 'inner.zip'}

    # Path traversal is flattened into the uploads folder.
    from app.routes import upload_routes
    import os
    escape = FileResource.query.filter_by(file_name='escape.txt').one()
    assert os.path.dirname(escape.file_path) == upload_routes.UPLOAD_FOLDER


def test_zip_with_nothing_supported_is_rejected(client):
    alice = _user()
    res = _upload_zip(client, alice, _zip([('setup.exe', b'MZ')]))
    assert res.status_code == 400
    assert FileResource.query.count() == 0


def test_non_zip_upload_is_rejected(client):
    alice = _user()
    res = _upload_zip(client, alice, io.BytesIO(b'not a zip'), name='fake.zip')
    assert res.status_code == 400
    assert 'not a valid ZIP' in res.json['skipped'][0]['reason']


# --- 3. Process dispatch ------------------------------------------------

def _process(client, user, code):
    return client.post(f'/api/datasources/unstructured/{code}/process', headers=_headers(user))


def test_process_sends_documents_to_rag_and_spreadsheets_to_excel_engine(client):
    from app.routes import datasource_routes
    from app.services.automated_metamind import visible_document_codes

    alice = _user()
    _upload_zip(client, alice, _zip([('policy.txt', TXT), ('sales.csv', CSV)]))
    doc = FileResource.query.filter_by(file_name='policy.txt').one()
    sheet = FileResource.query.filter_by(file_name='sales.csv').one()

    with patch.object(datasource_routes.llm_service, 'process_to_embeddings',
                      return_value={'status': 'success', 'chunk_count': 2}) as embed, \
         patch('app.services.automated_metamind.generate_router_config'), \
         patch('app.routes.database_routes._summarize_spreadsheet_table_for_metamind') as summarize:
        doc_res = _process(client, alice, doc.document_code)
        sheet_res = _process(client, alice, sheet.document_code)

    assert doc_res.status_code == 200, doc_res.json
    assert doc_res.json['data']['engine'] == ENGINE_RAG
    embed.assert_called_once()

    assert sheet_res.status_code == 200, sheet_res.json
    assert sheet_res.json['data']['engine'] == ENGINE_EXCEL
    connection = DatabaseConnection.query.one()
    assert connection.type == 'Excel' and connection.status == 'processed'
    assert summarize.called
    db.session.refresh(sheet)
    assert sheet.status == 'processed'
    assert sheet.linked_connection_ids == [connection.id]

    # The spreadsheet row is not a RAG document anywhere.
    assert visible_document_codes(alice.id) == [doc.document_code]
    datasources = client.get('/api/datasources/', headers=_headers(alice)).json['datasources']
    listed = sorted((d['category'], d['name']) for d in datasources)
    assert listed == [('file', 'policy.txt'), ('spreadsheet', connection.name)]


def test_reprocessing_a_spreadsheet_reuses_its_tables_and_delete_removes_them(client):
    from app.routes import datasource_routes

    alice = _user()
    _upload_zip(client, alice, _zip([('sales.csv', CSV)]))
    sheet = FileResource.query.one()

    with patch('app.services.automated_metamind.generate_router_config'), \
         patch('app.routes.database_routes._summarize_spreadsheet_table_for_metamind'):
        assert _process(client, alice, sheet.document_code).status_code == 200
        assert _process(client, alice, sheet.document_code).status_code == 200
    assert DatabaseConnection.query.count() == 1
    assert len(spreadsheet_service.list_all_tables()) == 1

    with patch.object(datasource_routes.llm_service, 'delete_document_vectors'):
        res = client.delete(f'/api/datasources/unstructured/{sheet.document_code}', headers=_headers(alice))
    assert res.status_code == 200
    assert DatabaseConnection.query.count() == 0
    assert spreadsheet_service.list_all_tables() == []


def test_mislabeled_spreadsheet_goes_to_excel_engine(client):
    alice = _user()
    _upload_zip(client, alice, _zip([('figures.docx', _xlsx_bytes())]))
    row = FileResource.query.one()
    assert row.file_type == 'documents'  # by its name

    with patch('app.services.automated_metamind.generate_router_config'), \
         patch('app.routes.database_routes._summarize_spreadsheet_table_for_metamind'):
        res = _process(client, alice, row.document_code)
    assert res.status_code == 200, res.json
    assert res.json['data']['engine'] == ENGINE_EXCEL
    db.session.refresh(row)
    assert row.file_type == SPREADSHEET_FILE_TYPE


def test_unsupported_content_is_marked_as_error(client):
    alice = _user()
    _upload_zip(client, alice, _zip([('broken.csv', b'\x00\x01\x02\xff' * 10)]))
    row = FileResource.query.one()
    res = _process(client, alice, row.document_code)
    assert res.status_code == 415
    db.session.refresh(row)
    assert row.status == 'error' and row.error_message


# --- 4. SharePoint ------------------------------------------------------

@pytest.fixture
def sharepoint_app(app):
    app.config.update(SHAREPOINT_CLIENT_ID='cid', SHAREPOINT_CLIENT_SECRET='secret',
                      SHAREPOINT_TENANT_ID='organizations')
    return app


def test_status_reports_not_configured(client):
    alice = _user()
    res = client.get('/api/sharepoint/status', headers=_headers(alice))
    assert res.status_code == 200
    assert res.json['configured'] is False and res.json['connected'] is False


def test_callback_rejects_unknown_state(sharepoint_app):
    client = sharepoint_app.test_client()
    res = client.get('/api/sharepoint/callback?state=forged&code=abc')
    assert res.status_code == 400
    assert b'sign-in failed' in res.data


def test_sharepoint_import_saves_selected_files(sharepoint_app):
    from app.services import sharepoint_service as sp

    client = sharepoint_app.test_client()
    alice = _user()

    metas = {
        'item1': {'id': 'item1', 'name': 'plan.txt', 'size': len(TXT), 'file': {}, 'webUrl': 'https://x/plan.txt'},
        'item2': {'id': 'item2', 'name': 'sales.csv', 'size': len(CSV), 'file': {}, 'webUrl': 'https://x/sales.csv'},
        'item3': {'id': 'item3', 'name': 'Folder', 'folder': {'childCount': 2}},
        'item4': {'id': 'item4', 'name': 'setup.exe', 'size': 5, 'file': {}},
    }
    bodies = {'item1': TXT, 'item2': CSV}

    def fake_get(user, url, params=None):
        return metas[url.rsplit('/', 1)[-1]]

    def fake_download(user, drive, item):
        return io.BytesIO(bodies[item])

    with patch.object(sp, '_graph_get', side_effect=fake_get), \
         patch.object(sp, '_download', side_effect=fake_download):
        res = client.post('/api/sharepoint/import', headers=_headers(alice),
                          json={'drive_id': 'b!drive', 'item_ids': list(metas)})

    assert res.status_code == 200, res.json
    names = sorted(f['file_name'] for f in res.json['files'])
    assert names == ['plan.txt', 'sales.csv']
    assert all(f['source'] == 'sharepoint' for f in res.json['files'])
    assert sorted(s['name'] for s in res.json['skipped']) == ['Folder', 'setup.exe']


def test_sharepoint_rejects_malformed_ids(sharepoint_app):
    client = sharepoint_app.test_client()
    alice = _user()
    res = client.post('/api/sharepoint/import', headers=_headers(alice),
                      json={'drive_id': '../../me', 'item_ids': ['x']})
    assert res.status_code == 502
    assert 'Invalid' in res.json['error']


def test_mislabeled_pdf_is_renamed_before_rag_loading(client):
    from app.routes import datasource_routes

    alice = _user()
    _upload_zip(client, alice, _zip([('scan.txt', PDF)]))
    row = FileResource.query.one()
    with patch.object(datasource_routes.llm_service, 'process_to_embeddings',
                      return_value={'status': 'success', 'chunk_count': 1}) as embed, \
         patch('app.services.automated_metamind.generate_router_config'):
        res = _process(client, alice, row.document_code)
    assert res.status_code == 200, res.json
    assert embed.call_args.args[0].endswith('.pdf')
    db.session.refresh(row)
    assert row.file_path.endswith('.pdf')
