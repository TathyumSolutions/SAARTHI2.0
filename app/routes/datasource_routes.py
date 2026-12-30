"""
Datasource API Routes
Handles data source connections (APIs, files, cloud storage)
"""
from flask import Blueprint, request, jsonify
from flask_jwt_extended import jwt_required, get_jwt_identity
import os
from app import db
from app.services.llm_service import LLMService
from app.models.file_resource import FileResource, rag_document_filter
from app.models.database_connection import DatabaseConnection
from app.models.api_connector import ApiConnector
from app.models.mcp_connector import McpConnector
from app.models.resource_mapping import ResourceMapping
from app.models.user import User
from app.utils.auth_helpers import get_current_user
from app.services.audit_service import log_event
from app.models.resource_scope import visibility_filter, is_session_local

bp = Blueprint('datasource', __name__, url_prefix='/api/datasources')


def _format_bytes(size):
    if not size:
        return None
    for unit in ('B', 'KB', 'MB', 'GB'):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == 'B' else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _database_description(conn):
    if (conn.type or '').lower() == 'excel':
        # One sheet per connection (see database_routes.create_excel_database) -
        # so source_tables always has exactly one entry; naming the sheet
        # here is more useful than a now-always-"1 table(s)" count.
        source_tables = (conn.config or {}).get('source_tables') or []
        sheet_name = source_tables[0].get('sheet') if source_tables else None
        row_count = (conn.config or {}).get('row_count')
        parts = ["Spreadsheet upload"]
        if sheet_name:
            parts.append(f'sheet "{sheet_name}"')
        if row_count:
            parts.append(f"{row_count} rows")
        return ", ".join(parts) + "."
    location = conn.database or conn.host or ''
    return f"{conn.type} database connection" + (f" to \"{location}\"." if location else ".")


def _file_description(resource):
    parts = [resource.file_type.upper() if resource.file_type else "Uploaded file"]
    size = _format_bytes(resource.file_size)
    if size:
        parts.append(size)
    return ", ".join(parts) + "."


def get_visible_datasources(user):
    """
    Every data source (database connection, uploaded file, API connector)
    visible to `user` - their own, plus anything explicitly granted to
    them via Resource Mapping. Same "own + granted" visibility rule used
    by automated_metamind.py, so this list always matches what the AI
    router can actually see for this user.
    """
    granted_by_type = {'database': set(), 'file': set(), 'api': set(), 'mcp': set()}
    for m in ResourceMapping.query.filter_by(user_id=user.id).all():
        if m.resource_type in granted_by_type:
            granted_by_type[m.resource_type].add(m.resource_id)

    # Shared resources only (no chat_session_id) - chat attachments
    # belong to their chat, not this list.
    databases = DatabaseConnection.query.filter(
        visibility_filter(DatabaseConnection, user.id, granted_by_type['database'])
    ).all()
    # A spreadsheet imported on the Files page is listed here through the
    # Excel connections Processing made from it, not as a file as well.
    files = FileResource.query.filter(
        visibility_filter(FileResource, user.id, granted_by_type['file']),
        rag_document_filter(),
    ).all()
    apis = ApiConnector.query.filter(
        visibility_filter(ApiConnector, user.id, granted_by_type['api'])
    ).all()
    mcp_servers = McpConnector.query.filter(
        visibility_filter(McpConnector, user.id, granted_by_type['mcp'])
    ).all()

    creator_ids = {r.created_by_user_id for r in (databases + files + apis + mcp_servers)}
    creators = {u.id: u for u in User.query.filter(User.id.in_(creator_ids or [-1])).all()}

    def _creator(resource):
        creator = creators.get(resource.created_by_user_id)
        return {
            'id': resource.created_by_user_id,
            'name': creator.name if creator else None,
            'email': creator.email if creator else None,
        }

    def _access(resource):
        return 'owner' if resource.created_by_user_id == user.id else 'shared'

    datasources = []
    for conn in databases:
        is_spreadsheet = (conn.type or '').lower() == 'excel'
        datasources.append({
            'id': conn.id,
            'type': 'database',
            # 'type' stays 'database' for every DatabaseConnection row (Excel included) so the
            # existing /api/datasources/database/<id>/... description+metadata endpoints, sharing,
            # and permission checks keep working unchanged. 'category' is purely a presentation
            # field so the UI can show Excel uploads as a distinct "Spreadsheet" data source.
            'category': 'spreadsheet' if is_spreadsheet else 'database',
            'name': conn.name,
            'subtype': conn.type,
            'description': conn.description or _database_description(conn),
            'has_custom_description': bool(conn.description),
            'metamind_summary': conn.metamind_summary,
            'status': conn.status,
            'error_message': conn.error_message,
            'creator': _creator(conn),
            'created_at': conn.created_at.isoformat() if conn.created_at else None,
            'access': _access(conn),
        })
    for f in files:
        datasources.append({
            'id': f.id,
            'document_code': f.document_code,
            'type': 'file',
            'category': 'file',
            'name': f.file_name,
            'subtype': (f.file_type or '').upper() or None,
            'description': f.description or _file_description(f),
            'has_custom_description': bool(f.description),
            'metamind_summary': f.metamind_summary,
            'status': f.status or 'uploaded',
            'error_message': f.error_message,
            'creator': _creator(f),
            'created_at': f.created_at.isoformat() if f.created_at else None,
            'access': _access(f),
        })
    for tool in apis:
        datasources.append({
            'id': tool.id,
            'type': 'api',
            'category': 'api',
            'name': tool.integration_name,
            'subtype': tool.method,
            'description': tool.api_description or f"API integration: {tool.integration_name}",
            'has_custom_description': bool(tool.api_description),
            'metamind_summary': tool.metamind_summary,
            'status': tool.status,
            'error_message': None,
            'creator': _creator(tool),
            'created_at': tool.created_at.isoformat() if tool.created_at else None,
            'access': _access(tool),
        })

    for server in mcp_servers:
        enabled = server.enabled_tools or []
        datasources.append({
            'id': server.id,
            'type': 'mcp',
            'category': 'mcp',
            'name': server.name,
            'subtype': 'MCP',
            'description': server.description or f"MCP server: {server.name}",
            'has_custom_description': bool(server.description),
            'metamind_summary': None,
            'status': server.status,
            'error_message': None,
            'tool_count': len(enabled),
            'creator': _creator(server),
            'created_at': server.created_at.isoformat() if server.created_at else None,
            'access': _access(server),
        })

    datasources.sort(key=lambda d: d['created_at'] or '', reverse=True)
    return datasources


@bp.route('/', methods=['GET'])
@jwt_required()
def get_datasources():
    """
    Get all data sources (database connections, files, API connectors)
    visible to the current user - their own, plus anything explicitly
    granted to them via Resource Mapping.
    Query params: type ('database' | 'file' | 'api')
    Response: { "datasources": [{id, type, name, description, status, creator, created_at}] }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required', 'datasources': []}), 401

    try:
        datasources = get_visible_datasources(current_user)

        type_filter = request.args.get('type')
        if type_filter:
            datasources = [d for d in datasources if d['type'] == type_filter]

        return jsonify({'datasources': datasources, 'count': len(datasources)}), 200
    except Exception as e:
        return jsonify({'error': str(e), 'datasources': []}), 500


_TYPE_MODELS = {
    'database': (DatabaseConnection, 'description'),
    'file': (FileResource, 'description'),
    'api': (ApiConnector, 'api_description'),
    'mcp': (McpConnector, 'description'),
}


def can_view_datasource(user, datasource_type, resource):
    """Whether `user` may see `resource`'s details: its creator, anyone it
    was granted to through Resource Mapping, or an admin of the company it
    belongs to - never someone else's chat attachment (session-local
    resource). Individual accounts are role=admin over themselves only, so
    being an admin alone never opens another tenant's resources."""
    if resource.created_by_user_id == user.id:
        return True
    if is_session_local(resource):
        return False
    is_granted = ResourceMapping.query.filter_by(
        resource_type=datasource_type, resource_id=resource.id, user_id=user.id
    ).first() is not None
    if is_granted:
        return True
    resource_company = getattr(resource, 'company_code', None)
    return user.role == 'admin' and resource_company is not None and resource_company == user.company_code


def _resource_or_404(datasource_type, datasource_id):
    if datasource_type not in _TYPE_MODELS:
        return None, None, (jsonify({'status': 'error', 'message': 'Unknown datasource type'}), 400)
    model, field_name = _TYPE_MODELS[datasource_type]
    resource = model.query.get(datasource_id)
    if not resource:
        return None, None, (jsonify({'status': 'error', 'message': 'Datasource not found'}), 404)
    return resource, field_name, None


@bp.route('/<datasource_type>/<int:datasource_id>/description', methods=['PUT'])
@jwt_required()
def update_datasource_description(datasource_type, datasource_id):
    """
    Set/update the human-readable description for one data source
    (database connection, file, or API connector). Stored on the resource
    itself (not just derived), and folded into that user's router config
    the next time it's regenerated - see automated_metamind.py's
    _introspect_visible_databases()/introspect_spreadsheets()/
    introspect_qdrant(), which already read api_description for API tools
    the same way.
    Request: { "description": "..." }
    Response: { "status": "success", "description": "..." }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({'status': 'error', 'message': 'Authentication required'}), 401

    resource, field_name, error = _resource_or_404(datasource_type, datasource_id)
    if error:
        return error

    if resource.created_by_user_id != current_user.id and (current_user.role != 'admin' or is_session_local(resource)):
        return jsonify({'status': 'error', 'message': 'Only the owner or a company admin can edit this description'}), 403

    description = ((request.get_json(silent=True) or {}).get('description') or '').strip()
    if datasource_type in ('api', 'mcp') and not description:
        return jsonify({'status': 'error', 'message': 'Integrations require a description'}), 400

    setattr(resource, field_name, description or None)
    db.session.commit()

    # No router config to refresh here anymore - it's computed live from
    # this resource's own description column on every chat query, so the
    # very next query already sees the new description with nothing to
    # proactively warm.

    return jsonify({'status': 'success', 'description': getattr(resource, field_name)}), 200


def datasource_metadata(user_id, datasource_type, resource):
    """
    Slices this one user's live-computed router config down to just the
    tables/tools/documents that belong to `resource`, for the Knowledge
    Base "Details" popup - summary section from build_routing_menu_summary(),
    full section from generate_router_config()'s own return value. Router
    config tables aren't tagged with which connection produced them once
    merged (see automated_metamind.py's docstrings), so a plain PostgreSQL
    connection's Details show every DB table this user can see; Excel
    connections and files can be scoped exactly via their own table/doc
    codes.
    """
    if datasource_type == 'mcp':
        # An MCP server's tools come from its own last sync, not the
        # router config - no need to build the whole menu for it.
        tools = resource.enabled_tool_specs()
        return (
            {'datasource': 'MCP', 'server': resource.name,
             'tools': [{'name': t.get('name'), 'description': t.get('description')} for t in tools]},
            {'datasource': 'MCP', 'server': resource.name, 'server_info': resource.server_info, 'tools': tools},
        )

    from app.services.automated_metamind import generate_router_config, build_routing_menu_summary
    from app.services import spreadsheet_service

    # The schema captured the last time each database was processed, not a
    # fresh COUNT(*) and column profile of every visible table: on a big
    # database that live scan made the popup take minutes to open.
    menu = generate_router_config(user_id, use_cached_metadata=True)
    summary_menu = build_routing_menu_summary(menu) if menu else {}
    summary = (summary_menu.get('routing_menu_summary', {}) if summary_menu else {}).get('datasources', {})
    full = ((menu or {}).get('routing_menu', {})).get('datasources', {})

    # The persisted metamind_summary column (see automated_metamind.py's
    # _persist_metamind_summary) - what the AI router actually last saw for
    # this exact resource, kept separate from the user's own `description`.
    metamind_summary = getattr(resource, 'metamind_summary', None)

    if datasource_type == 'database':
        if (resource.type or '').lower() == 'excel':
            try:
                table_names = {t['table'] for t in spreadsheet_service.get_tables_for_connection(resource.id)}
            except Exception:
                table_names = set()
            summary_tables = {k: v for k, v in summary.get('SPREADSHEET', {}).get('tables', {}).items() if k in table_names}
            full_tables = {k: v for k, v in full.get('SPREADSHEET', {}).get('tables', {}).items() if k in table_names}
            return (
                {'datasource': 'SPREADSHEET', 'metamind_summary': metamind_summary, 'tables': summary_tables},
                {'datasource': 'SPREADSHEET', 'tables': full_tables},
            )
        return (
            {'datasource': 'DB', 'metamind_summary': metamind_summary, 'tables': summary.get('DB', {}).get('tables', {})},
            {'datasource': 'DB', 'tables': full.get('DB', {}).get('tables', {})},
        )

    if datasource_type == 'file':
        summary_docs = [d for d in summary.get('FILES', {}).get('documents', []) if d.get('document_code') == resource.document_code]
        full_docs = [d for d in full.get('FILES', {}).get('vector_store_info', {}).get('documents', []) if d.get('document_code') == resource.document_code]
        return (
            {'datasource': 'FILES', 'metamind_summary': metamind_summary, 'documents': summary_docs},
            {'datasource': 'FILES', 'documents': full_docs, 'collection': full.get('FILES', {}).get('vector_store_info', {}).get('collection')},
        )

    if datasource_type == 'api':
        summary_tools = [t for t in summary.get('API', {}).get('registered_tools', []) if t.get('name') == resource.integration_name]
        full_tools = [t for t in full.get('API', {}).get('registered_tools', []) if t.get('name') == resource.integration_name]
        return (
            {'datasource': 'API', 'metamind_summary': metamind_summary, 'registered_tools': summary_tools},
            {'datasource': 'API', 'registered_tools': full_tools},
        )

    return {}, {}


@bp.route('/<datasource_type>/<int:datasource_id>/metadata', methods=['GET'])
@jwt_required()
def get_datasource_metadata(datasource_type, datasource_id):
    """
    Powers the Knowledge Base "Details" popup for one data source: the
    metamind info the AI router actually sees for it, split into a
    lightweight summary (names/descriptions/columns only) and the full
    metadata (types, null/unique counts, sample values, row counts, etc).
    Response: { "status": "success", "summary": {...}, "metadata": {...} }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({'status': 'error', 'message': 'Authentication required'}), 401

    resource, _field_name, error = _resource_or_404(datasource_type, datasource_id)
    if error:
        return error

    if not can_view_datasource(current_user, datasource_type, resource):
        return jsonify({'status': 'error', 'message': 'You do not have access to this datasource'}), 403

    try:
        summary, metadata = datasource_metadata(current_user.id, datasource_type, resource)
        return jsonify({'status': 'success', 'summary': summary, 'metadata': metadata}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@bp.route('/', methods=['POST'])
@jwt_required()
def create_datasource():
    """
    Create new data source connection
    Request: { "name": "Salesforce", "type": "api", "config": {...}, "workspace_id": 1 }
    Response: { "datasource": {...}, "message": "Datasource created" }
    """
    # TODO: Implement create datasource logic
    pass

@bp.route('/<int:datasource_id>', methods=['GET'])
@jwt_required()
def get_datasource(datasource_id):
    """
    Get specific datasource details
    Response: { "datasource": {...} }
    """
    # TODO: Implement get datasource details
    pass

@bp.route('/<int:datasource_id>', methods=['PUT'])
@jwt_required()
def update_datasource(datasource_id):
    """
    Update datasource configuration
    Request: { "name": "...", "config": {...} }
    Response: { "datasource": {...}, "message": "Datasource updated" }
    """
    # TODO: Implement update datasource logic
    pass

# @bp.route('/<int:datasource_id>', methods=['DELETE'])
# @jwt_required()
# def delete_datasource(datasource_id):
#     """
#     Delete datasource
#     Response: { "message": "Datasource deleted" }
#     """
#     #  Implement delete datasource logic
#     pass

@bp.route('/<int:datasource_id>/sync', methods=['POST'])
@jwt_required()
def sync_datasource(datasource_id):
    """
    Trigger data sync for datasource
    Response: { "status": "syncing", "job_id": "..." }
    """
    # TODO: Implement sync logic
    pass

@bp.route('/<int:datasource_id>/test', methods=['POST'])
@jwt_required()
def test_datasource(datasource_id):
    """
    Test datasource connection
    Response: { "status": "success/failed", "error": null }
    """
    # TODO: Implement test connection logic
    pass

@bp.route('/types', methods=['GET'])
@jwt_required()
def get_datasource_types():
    """
    Get supported datasource types
    Response: { "types": ["api", "file", "s3", "gcs", "azure_blob", "ftp"] }
    """
    # TODO: Implement get types logic
    pass

@bp.route('/upload', methods=['POST'])
@jwt_required()
def upload_file():
    """
    Upload file as datasource
    Form data: file, name, workspace_id
    Response: { "datasource": {...}, "message": "File uploaded" }
    """
    # TODO: Implement file upload logic
    pass

llm_service = LLMService()


def delete_file_resource(resource, strict=True):
    """
    Deletes a FileResource and everything hanging off it: its Qdrant
    chunks, the file on disk, its Resource Mapping grants, and the row
    itself (with its metamind_summary). The single deletion path for both
    the Knowledge Base delete button and a chat session's attachments
    being deleted with it (see app/services/session_resource_service.py).
    Commits.

    strict=False (the chat-deletion cascade) logs a failed vector/disk
    cleanup and still removes the row - with the row gone the leftover
    chunks are unreachable anyway (retrieval is scoped by the document
    codes of existing rows), and a chat being deleted must not be blocked
    by e.g. Qdrant being briefly down.
    """
    try:
        llm_service.delete_document_vectors(resource.document_code)
    except Exception as e:
        if strict:
            raise
        print(f"⚠️ Could not delete Qdrant chunks for {resource.document_code}: {e}")

    if resource.file_path and os.path.exists(resource.file_path):
        try:
            os.remove(resource.file_path)
        except Exception as e:
            if strict:
                raise
            print(f"⚠️ Could not remove {resource.file_path}: {e}")

    # A spreadsheet's tables were made from this file by Process - they go
    # with it (see file_processing_service.py).
    if resource.linked_connection_ids:
        from app.routes.database_routes import delete_connection_resource
        from app.services.file_processing_service import linked_connections
        for connection in linked_connections(resource):
            try:
                delete_connection_resource(connection)
            except Exception as e:
                if strict:
                    raise
                print(f"⚠️ Could not delete connection {connection.id} made from {resource.document_code}: {e}")

    ResourceMapping.query.filter_by(resource_type='file', resource_id=resource.id).delete()
    db.session.delete(resource)
    db.session.commit()


@bp.route('/unstructured/<document_code>', methods=['DELETE'])
@jwt_required()
def delete_datasource(document_code):
    """
    Delete a file: its FileResource row, Qdrant vector chunks, and the
    physical file on disk.
    Response: { "message": "Datasource deleted completely" }
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({"status": "error", "message": "Authentication required"}), 401

    try:
        resource = FileResource.query.filter_by(document_code=document_code).first()
        if not resource:
            return jsonify({"status": "error", "message": f"Document code {document_code} not found."}), 404

        if resource.created_by_user_id != current_user.id and (current_user.role != 'admin' or is_session_local(resource)):
            return jsonify({"status": "error", "message": "Only the uploader or a company admin can delete this file"}), 403

        file_name = resource.file_name
        resource_id = resource.id
        delete_file_resource(resource)

        log_event('file_deleted', company_code=current_user.company_code, user_id=current_user.id,
                   resource_type='file', resource_id=resource_id, details={'document_code': document_code})

        return jsonify({
            "status": "success",
            "message": f"Successfully deleted {file_name} from system storage and Qdrant vectors."
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e)}), 500

@bp.route('/unstructured/<document_code>/process', methods=['POST'])
@jwt_required()
def process_unstructured_file(document_code):
    """
    Process one file. Its real type is inspected first (see
    app/services/file_processing_service.py): documents go to the RAG
    engine below, Excel/CSV to the Excel engine.
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({"status": "error", "message": "Authentication required"}), 401

    resource = FileResource.query.filter_by(document_code=document_code).first()
    if not resource:
        return jsonify({"status": "error", "message": f"Document code {document_code} not found."}), 404

    if resource.created_by_user_id != current_user.id and (current_user.role != 'admin' or is_session_local(resource)):
        return jsonify({"status": "error", "message": "Only the uploader or a company admin can process this file"}), 403

    from app.services.file_processing_service import process_file_resource
    payload, http_status = process_file_resource(current_user, resource)
    return jsonify(payload), http_status


def run_unstructured_process(current_user, resource):
    """
    The RAG engine: embeds one document's chunks into Qdrant and checks the
    router can see it. Permission checks are the caller's job. Returns
    (response payload, HTTP status).
    """
    document_code = resource.document_code
    try:
        # A chat attachment is embedded exactly like any other file - its
        # chunks just also carry which chat they belong to, and the router
        # check below has to look inside that chat to see it.
        local_kwargs = (
            {'chat_session_id': resource.chat_session_id} if is_session_local(resource) else {}
        )

        file_path = resource.file_path
        resource.status = 'processing'
        resource.error_message = None
        db.session.commit()

        # Trigger the AI Pipeline
        if file_path and os.path.exists(file_path):
            # PASSING document_code here is essential for the Vector DB
            result = llm_service.process_to_embeddings(
                file_path, document_code=document_code,
                extra_metadata={'scope': resource.scope, **local_kwargs},
            )

            if "error" in result:
                print(f"❌ Error processing document {document_code}: {result['error']}")
                resource.status = 'error'
                resource.error_message = str(result['error'])
                db.session.commit()
                return {"status": "error", "message": "Something went wrong while processing this file. Please try again."}, 500

            # Content-aware topic summary generated once, from the document's
            # actual text - see llm_service.process_to_embeddings(). Set here
            # rather than left to introspect_qdrant(), which only ever sees
            # chunk counts (no text) and regenerates on every router config
            # rebuild - far too often to also be the one re-summarizing content.
            # _summarize_document_topics() deliberately swallows its own LLM
            # failures and returns None rather than blocking embedding - but
            # every successfully processed file still needs *some*
            # metamind_summary stored (it's what the router actually reads to
            # decide FILES is relevant - see introspect_qdrant()), so a
            # generic fallback fills in when the rich summary call hiccupped,
            # instead of silently leaving this file with none at all.
            resource.metamind_summary = result.get('content_summary') or (
                f"Uploaded {resource.file_type or 'file'} - {result.get('chunk_count', 0)} chunk(s) indexed."
            )

            # Sanity check that this file is actually visible to the router
            # now (e.g. Qdrant is reachable and the new points are there) -
            # nothing is cached from this call, but a failure here means the
            # file won't actually be answerable yet, so it's still worth
            # surfacing as a processing failure rather than a false "processed".
            from app.services.automated_metamind import generate_router_config
            try:
                generate_router_config(user_id=current_user.id, **local_kwargs)
            except Exception as e:
                print(f"❌ Error verifying router visibility after processing {document_code}: {e}")
                resource.status = 'error'
                resource.error_message = 'Processed successfully, but the AI router could not be verified.'
                db.session.commit()
                return {"status": "error", "message": "Something went wrong while activating this file. Please try again."}, 500

            resource.status = 'processed'
            resource.error_message = None
            db.session.commit()

            log_event('file_processed', company_code=current_user.company_code, user_id=current_user.id,
                       resource_type='file', resource_id=resource.id, details={'document_code': document_code})

            return {
                "status": "success",
                "message": "File processed and added to your knowledge base.",
                "processing_message": result.get("message"),
                "data": {
                    "filename": resource.file_name,
                    "chunk_count": result.get("chunk_count")
                }
            }, 200
        else:
            resource.status = 'error'
            resource.error_message = 'Physical file could not be located on disk.'
            db.session.commit()
            return {"status": "error", "message": "Physical file could not be located on disk."}, 404

    except Exception as e:
        # Catch-all for system errors
        print(f"❌ Unexpected error processing document {document_code}: {e}")
        try:
            resource.status = 'error'
            resource.error_message = str(e)
            db.session.commit()
        except Exception:
            db.session.rollback()
        return {"status": "error", "message": "Something went wrong while processing this file. Please try again."}, 500

# Minimal GET route to keep the blueprint valid