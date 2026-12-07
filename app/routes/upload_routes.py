"""
File Upload API Routes
Handles unstructured data file uploads with document code generation
"""
import os
from flask import Blueprint, request, jsonify, send_file
from werkzeug.utils import secure_filename
from datetime import datetime
from flask_jwt_extended import jwt_required
from app import db, limiter
from app.models.file_resource import FileResource, SOURCE_UPLOAD
from app.models.resource_mapping import ResourceMapping
from app.utils.auth_helpers import get_current_user
from app.services.audit_service import log_event
from app.models.resource_scope import SCOPE_SHARED, is_session_local
from app.services.ingestion.file_types import ALLOWED_UPLOAD_EXTENSIONS, FILE_TYPE_EXTENSIONS, SPREADSHEET_EXTENSIONS, extension_of

try:
    import magic
except ImportError:
    magic = None

upload_bp = Blueprint('upload_bp', __name__)

UPLOAD_FOLDER = os.path.join(os.getcwd(), 'uploads')
# Local uploads accept each category's formats (file_types.py); ZIP and
# SharePoint imports also bring Excel/CSV, which Process sends to the
# spreadsheet engine (see file_processing_service.py).
ALLOWED_EXTENSIONS = ALLOWED_UPLOAD_EXTENSIONS | set(SPREADSHEET_EXTENSIONS)

# Regardless of what extension a file claims, its actual bytes should
# never sniff as one of these - executables and scripts disguised with a
# "safe" extension (e.g. a renamed .exe uploaded as "report.pdf"). This is
# deliberately a denylist of dangerous types rather than an allow-list of
# every legitimate MIME variant per extension: an allow-list would need
# exhaustive per-extension coverage (libmagic reports several valid
# variants for the same real format) and risks rejecting genuine files:
# a denylist targets the actual threat without that fragility.
_DANGEROUS_MIME_PREFIXES = (
    'application/x-executable',
    'application/x-dosexec',
    'application/x-sharedlib',
    'application/x-elf',
    'application/x-mach-binary',
    'application/x-msdownload',
    'text/x-shellscript',
    'text/x-python',
    'text/x-perl',
    'text/x-php',
)


def allowed_file(filename):
    return extension_of(filename) in ALLOWED_EXTENSIONS


def sniff_dangerous_content(file_path):
    """Returns the sniffed MIME type if the file's actual bytes match a
    known-dangerous type, else None. Fails open (returns None) if magic
    isn't available or sniffing errors, rather than blocking uploads over
    an unrelated failure in the sniffing library itself."""
    if not magic:
        return None
    try:
        mime = magic.from_file(file_path, mime=True)
    except Exception as e:
        print(f"⚠️  Could not sniff content type for {file_path}: {e}")
        return None
    if mime and mime.startswith(_DANGEROUS_MIME_PREFIXES):
        return mime
    return None


def save_unstructured_upload(current_user, file, file_type, description=None,
                             scope=SCOPE_SHARED, chat_session_id=None,
                             source=SOURCE_UPLOAD, source_ref=None):
    """
    Saves one uploaded file to disk and creates its FileResource row
    (status 'uploaded' - embedding happens on Process, same as always).
    Shared by the Unstructured Data upload and the chat attach (+) button,
    which passes scope='session_local' + its chat_session_id, and by the
    Files page's ZIP/SharePoint imports, which pass source + source_ref.

    Returns the FileResource. Raises ValueError (message safe to show the
    user) for a disallowed or dangerous file.
    """
    if not (file and allowed_file(file.filename)):
        raise ValueError(f'File type not allowed: {file.filename if file else ""}')

    category_exts = FILE_TYPE_EXTENSIONS.get(file_type)
    if category_exts and extension_of(file.filename) not in category_exts:
        raise ValueError(
            f"'{file.filename}' can't be uploaded under {file_type.capitalize()} - "
            f"accepted formats: {', '.join('.' + e for e in category_exts)}"
        )

    if not os.path.exists(UPLOAD_FOLDER):
        os.makedirs(UPLOAD_FOLDER)

    filename = secure_filename(file.filename)

    # Generate unique filename if exists
    base_name, ext = os.path.splitext(filename)
    counter = 1
    while os.path.exists(os.path.join(UPLOAD_FOLDER, filename)):
        filename = f"{base_name}_{counter}{ext}"
        counter += 1

    save_path = os.path.join(UPLOAD_FOLDER, filename)
    file.save(save_path)

    dangerous_mime = sniff_dangerous_content(save_path)
    if dangerous_mime:
        os.remove(save_path)
        print(f"⚠️  Rejected upload '{file.filename}': sniffed as {dangerous_mime}")
        raise ValueError(f"'{file.filename}' was rejected: its content doesn't match a safe file type.")

    file_size = os.path.getsize(save_path)
    now = datetime.now()
    code_prefix = {
        'documents': 'DOC',
        'images': 'IMG',
        'videos': 'VID',
        'audio': 'AUD',
        'emails': 'EML',
        'spreadsheets': 'XLS',
    }.get(file_type, 'FILE')
    initials = filename[:3].upper()
    doc_code = f"{code_prefix}-{initials}-{now.strftime('%Y%m%d-%H%M%S')}"
    # Several files with the same first letters uploaded in the same second
    # (easy with a multi-file attach) would otherwise collide on the unique
    # document_code.
    unique_code, n = doc_code, 2
    while FileResource.query.filter_by(document_code=unique_code).first():
        unique_code = f"{doc_code}-{n}"
        n += 1

    resource = FileResource(
        document_code=unique_code,
        file_name=filename,
        file_type=file_type,
        file_size=file_size,
        file_path=save_path,
        description=description,
        company_code=current_user.company_code,
        created_by_user_id=current_user.id,
        scope=scope,
        chat_session_id=chat_session_id,
        source=source,
        source_ref=source_ref,
    )
    db.session.add(resource)
    db.session.commit()

    log_event('file_uploaded', company_code=current_user.company_code, user_id=current_user.id,
               resource_type='file', resource_id=resource.id,
               details={'file_name': filename, 'scope': scope, 'source': source,
                        **({'chat_session_id': chat_session_id} if chat_session_id else {})})
    return resource


@upload_bp.route('/api/upload/unstructured', methods=['POST'])
@jwt_required()
@limiter.limit("20 per minute")
def upload_unstructured():
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    if 'files' not in request.files:
        return jsonify({'error': 'No files part'}), 400

    files = request.files.getlist('files')
    file_type = request.form.get('file_type')
    description = (request.form.get('description') or '').strip() or None
    if not file_type:
        return jsonify({'error': 'No file type provided'}), 400

    uploaded_files = []
    for file in files:
        try:
            resource = save_unstructured_upload(current_user, file, file_type, description)
        except ValueError as e:
            return jsonify({'error': str(e)}), 400
        uploaded_files.append(resource.to_dict())

    return jsonify({'files': uploaded_files}), 200


@upload_bp.route('/api/upload/files', methods=['GET'])
@jwt_required()
def get_uploaded_files():
    """
    Files a non-admin user uploads are private to them - nothing is
    auto-shared. This lists files the current user created themselves,
    plus any files a company admin has explicitly granted them access to
    via Resource Mapping.
    """
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    # Shared files only - files attached in a chat belong to that chat
    # (see app/models/resource_scope.py), not the Unstructured Data list.
    own_files = FileResource.query.filter_by(created_by_user_id=current_user.id, scope=SCOPE_SHARED).all()

    from app.models.resource_mapping import ResourceMapping
    granted_ids = [
        m.resource_id for m in ResourceMapping.query.filter_by(
            resource_type='file', user_id=current_user.id
        ).all()
    ]
    granted_files = FileResource.query.filter(
        FileResource.id.in_(granted_ids), FileResource.scope == SCOPE_SHARED
    ).all() if granted_ids else []

    seen_ids = set()
    files = []
    for f in own_files + granted_files:
        if f.id not in seen_ids:
            seen_ids.add(f.id)
            files.append(f.to_dict())

    return jsonify({'files': files}), 200


def _can_access_file(resource, user):
    """Own, admin, or explicitly granted via Resource Mapping - same
    "own + granted" rule used everywhere else (see datasource_routes.py's
    get_visible_datasources). A file attached in a chat is its uploader's
    alone - no admin override, no grant."""
    if resource.created_by_user_id == user.id:
        return True
    if is_session_local(resource):
        return False
    if user.role == 'admin':
        return True
    from app.models.resource_mapping import ResourceMapping
    return ResourceMapping.query.filter_by(
        resource_type='file', resource_id=resource.id, user_id=user.id
    ).first() is not None


@upload_bp.route('/api/files/view/<document_code>', methods=['GET'])
@jwt_required()
def view_file(document_code):
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    resource = FileResource.query.filter_by(document_code=document_code).first()
    if not resource:
        return jsonify({'error': 'File not found'}), 404

    if not _can_access_file(resource, current_user):
        return jsonify({'error': 'You do not have access to this file'}), 403

    if not resource.file_path or not os.path.exists(resource.file_path):
        return jsonify({'error': 'File not found on disk'}), 404

    return send_file(resource.file_path, as_attachment=False)


@upload_bp.route('/api/files/download/<document_code>', methods=['GET'])
@jwt_required()
def download_file(document_code):
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    resource = FileResource.query.filter_by(document_code=document_code).first()
    if not resource:
        return jsonify({'error': 'File not found'}), 404

    if not _can_access_file(resource, current_user):
        return jsonify({'error': 'You do not have access to this file'}), 403

    if not resource.file_path or not os.path.exists(resource.file_path):
        return jsonify({'error': 'File not found on disk'}), 404

    return send_file(resource.file_path, as_attachment=True, download_name=resource.file_name)


@upload_bp.route('/api/files/<document_code>', methods=['DELETE'])
@jwt_required()
def delete_file(document_code):
    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    resource = FileResource.query.filter_by(document_code=document_code).first()
    if not resource:
        return jsonify({'error': 'File not found'}), 404

    if resource.created_by_user_id != current_user.id and (current_user.role != 'admin' or is_session_local(resource)):
        return jsonify({'error': 'Only the uploader or a company admin can delete this file'}), 403

    resource_id = resource.id
    from app.routes.datasource_routes import delete_file_resource
    try:
        # Vectors, file on disk, grants, linked spreadsheet tables, the row.
        delete_file_resource(resource)
    except Exception as e:
        db.session.rollback()
        return jsonify({'error': f'Failed to delete file: {str(e)}'}), 500

    log_event('file_deleted', company_code=current_user.company_code, user_id=current_user.id,
               resource_type='file', resource_id=resource_id)

    return jsonify({'message': 'File deleted successfully'}), 200


@upload_bp.route('/api/upload/zip', methods=['POST'])
@jwt_required()
@limiter.limit("10 per minute")
def upload_zip():
    """
    Uploads one or more ZIP folders and extracts every supported file
    (PDF, Word, text, Markdown, Excel, CSV) into its own Files row, ready
    for Process - which then sends each to the RAG or Excel engine by its
    type. Unsupported or unsafe entries are skipped and reported.
    Form data: files (one or more .zip), description (optional).
    Response: { "files": [...], "skipped": [{"name", "reason"}] }
    """
    from app.services.file_import_service import import_zip, safe_archive_name

    current_user = get_current_user()
    if not current_user:
        return jsonify({'error': 'Authentication required'}), 401

    archives = [f for f in request.files.getlist('files') if f and f.filename]
    if not archives:
        return jsonify({'error': 'No ZIP file selected'}), 400
    description = (request.form.get('description') or '').strip() or None

    imported, skipped = [], []
    for archive in archives:
        name = safe_archive_name(archive.filename)
        if not name.lower().endswith('.zip'):
            skipped.append({'name': name, 'reason': 'Not a .zip file.'})
            continue
        try:
            report = import_zip(current_user, archive.stream, name, description=description)
        except ValueError as e:
            skipped.append({'name': name, 'reason': str(e)})
            continue
        imported.extend(report.imported)
        skipped.extend(report.skipped)

    if not imported:
        return jsonify({'error': 'No supported files were found in the ZIP.', 'files': [], 'skipped': skipped}), 400
    return jsonify({'files': imported, 'skipped': skipped}), 200
