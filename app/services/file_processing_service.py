"""
Process dispatcher for the Files page.

Pressing Process on a file inspects what the file really is (see
file_type_detection.py) and hands it to the engine built for that type:

  - documents, images, audio, video, email -> the RAG engine
    (datasource_routes.run_unstructured_process: chunk + embed into Qdrant)
  - spreadsheets (Excel, CSV)              -> the Excel engine
    (database_routes.create_spreadsheet_connections + run_connection_process:
    one Parquet-backed connection per sheet, summarized for the router)

A spreadsheet's FileResource row stays on the Files page as the record of
the import; the connections it produces are listed on the Spreadsheet page
too and are what the router actually queries. Its ids are kept on the row
(linked_connection_ids), so re-processing reuses them instead of creating
duplicates, and deleting the row deletes them (see delete_file_resource).
"""
from __future__ import annotations

import os

from app import db
from app.models.database_connection import DatabaseConnection
from app.services.audit_service import log_event
from app.services.file_type_detection import ENGINE_EXCEL, ENGINE_RAG, detect


def _fail(resource, message, http_status):
    resource.status = 'error'
    resource.error_message = message
    db.session.commit()
    return {'status': 'error', 'message': message}, http_status


def linked_connections(resource):
    """The live DatabaseConnection rows this file's earlier Processing
    created (rows deleted on the Spreadsheet page since are dropped)."""
    ids = [i for i in (resource.linked_connection_ids or []) if isinstance(i, int)]
    if not ids:
        return []
    return DatabaseConnection.query.filter(DatabaseConnection.id.in_(ids)).order_by(DatabaseConnection.id).all()


def _match_extension(resource, ext):
    root, current = os.path.splitext(resource.file_path)
    if current.lstrip('.').lower() == ext:
        return
    new_path, n = f'{root}.{ext}', 2
    while os.path.exists(new_path):
        new_path = f'{root}_{n}.{ext}'
        n += 1
    os.rename(resource.file_path, new_path)
    resource.file_path = new_path
    db.session.commit()


def process_file_resource(user, resource):
    """Detects `resource`'s type and runs the matching engine. Permission
    checks are the caller's job. Returns (response payload, HTTP status);
    the payload's data.engine says which engine ran."""
    if not resource.file_path or not os.path.exists(resource.file_path):
        return _fail(resource, 'Physical file could not be located on disk.', 404)

    detection = detect(resource.file_path, resource.file_name)
    if not detection.supported:
        return _fail(resource, detection.reason or 'Unsupported file type.', 415)

    # Keep the row's type in step with what the content actually is - it
    # decides whether the row counts as a RAG document (rag_document_filter).
    if detection.file_type and resource.file_type != detection.file_type:
        resource.file_type = detection.file_type
        db.session.commit()

    if detection.engine == ENGINE_RAG:
        # The ingestion loaders pick by the path's extension - give a
        # mislabeled file (e.g. a PDF named .txt) the extension its
        # content really has before loading it.
        _match_extension(resource, detection.extension)
        from app.routes.datasource_routes import run_unstructured_process
        payload, http_status = run_unstructured_process(user, resource)
        payload.setdefault('data', {})
        payload['data'].update({'engine': ENGINE_RAG, 'detected_type': detection.label})
        return payload, http_status

    if detection.engine == ENGINE_EXCEL:
        return _process_spreadsheet(user, resource, detection)

    return _fail(resource, 'Unsupported file type.', 415)


def _process_spreadsheet(user, resource, detection):
    from app.routes.database_routes import create_spreadsheet_connections, run_connection_process

    resource.status = 'processing'
    resource.error_message = None
    db.session.commit()

    connections = linked_connections(resource)
    if not connections:
        # Name the tables after the file, with the extension the content
        # really has so the reader picks the right parser.
        stem = os.path.splitext(resource.file_name)[0] or 'spreadsheet'
        parse_name = f'{stem}.{detection.extension}'
        try:
            with open(resource.file_path, 'rb') as fh:
                data = fh.read()
            connections, *_ = create_spreadsheet_connections(
                user, data, parse_name, stem,
                custom_description=resource.description,
                scope=resource.scope, chat_session_id=resource.chat_session_id,
            )
        except ValueError as e:
            return _fail(resource, str(e), 400)
        except Exception as e:
            db.session.rollback()
            print(f"❌ Excel engine could not read {resource.document_code}: {e}")
            return _fail(resource, 'This spreadsheet could not be read. Check that it is a valid Excel or CSV file.', 400)
        resource.linked_connection_ids = [c.id for c in connections]
        db.session.commit()

    tables, failures = [], []
    for connection in connections:
        payload, http_status = run_connection_process(user, connection)
        if http_status >= 400:
            failures.append(f"{connection.name}: {payload.get('message')}")
        else:
            tables.append(connection.name)

    if failures:
        return _fail(resource, '; '.join(failures), 500)

    resource.status = 'processed'
    resource.error_message = None
    resource.metamind_summary = (
        f"Spreadsheet processed into {len(connections)} table(s): {', '.join(tables)}."
    )
    db.session.commit()

    log_event('file_processed', company_code=user.company_code, user_id=user.id,
              resource_type='file', resource_id=resource.id,
              details={'document_code': resource.document_code, 'engine': ENGINE_EXCEL,
                       'connection_ids': resource.linked_connection_ids})

    return {
        'status': 'success',
        'message': 'Spreadsheet processed - its tables are ready for queries.',
        'processing_message': f"Excel engine: {len(tables)} table(s) created from {detection.label}.",
        'data': {
            'filename': resource.file_name,
            'engine': ENGINE_EXCEL,
            'detected_type': detection.label,
            'tables': tables,
            'connection_ids': resource.linked_connection_ids,
        },
    }, 200
