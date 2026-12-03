"""
File Resource Model - metadata for an uploaded unstructured-data file.
Replaces the old flat uploads/file_metadata.json file, which had no
tenant tagging at all and no query/index capability.
"""
from app import db
from app.models.resource_scope import ResourceScopeMixin
from datetime import datetime

# file_type for an Excel/CSV file brought in through the Files page (ZIP
# folder or SharePoint import). Such a row is only the Files page's record
# of the raw upload: its data lives in the Parquet-backed DatabaseConnection
# rows Process creates (see linked_connection_ids), so it is never itself
# a RAG document - see rag_document_filter().
SPREADSHEET_FILE_TYPE = 'spreadsheets'

# Where a file came from (FileResource.source).
SOURCE_UPLOAD = 'upload'
SOURCE_ZIP = 'zip'
SOURCE_SHAREPOINT = 'sharepoint'


class FileResource(ResourceScopeMixin, db.Model):
    __bind_key__ = 'resources'
    __tablename__ = 'files'

    id = db.Column(db.Integer, primary_key=True)
    document_code = db.Column(db.String(100), unique=True, nullable=False, index=True)
    file_name = db.Column(db.String(255), nullable=False)
    file_type = db.Column(db.String(50))
    file_size = db.Column(db.Integer)
    file_path = db.Column(db.Text, nullable=False)

    # User-editable description, shown alongside (and folded into) the
    # metamind-generated schema info - see automated_metamind.py's
    # introspect_qdrant(). Falls back to an auto-generated blurb when unset.
    description = db.Column(db.Text, nullable=True)

    # uploaded -> processing -> processed, or error (see error_message).
    status = db.Column(db.String(20), default='uploaded', nullable=False)
    error_message = db.Column(db.Text, nullable=True)

    # AI-generated summary of what metamind actually indexed for this file
    # (chunk counts/content breakdown) - kept separate from the user's own
    # `description` above. Written by automated_metamind.py's
    # introspect_qdrant() every time this file's chunks are (re)counted.
    metamind_summary = db.Column(db.Text, nullable=True)

    # upload | zip | sharepoint, plus where exactly inside that source the
    # file was (ZIP name + path inside it, or the SharePoint web URL).
    source = db.Column(db.String(20), nullable=True, default=SOURCE_UPLOAD)
    source_ref = db.Column(db.Text, nullable=True)

    # For a spreadsheet row: ids of the DatabaseConnection rows (one per
    # sheet) that Process created from it - see file_processing_service.
    linked_connection_ids = db.Column(db.JSON, nullable=True)

    company_code = db.Column(db.String(50), nullable=True, index=True)
    created_by_user_id = db.Column(db.Integer, nullable=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'document_code': self.document_code,
            'file_name': self.file_name,
            'file_type': self.file_type,
            'file_size': self.file_size,
            'file_path': self.file_path,
            'description': self.description,
            'status': self.status,
            'error_message': self.error_message,
            'metamind_summary': self.metamind_summary,
            'source': self.source or SOURCE_UPLOAD,
            'source_ref': self.source_ref,
            'linked_connection_ids': self.linked_connection_ids or [],
            'company_code': self.company_code,
            'created_by_user_id': self.created_by_user_id,
            'upload_date': self.created_at.strftime('%Y-%m-%d %H:%M') if self.created_at else None,
        }


def rag_document_filter():
    """SQLAlchemy filter for rows that are RAG documents (everything except
    spreadsheet rows, whose data is served by their linked connections)."""
    return db.or_(FileResource.file_type.is_(None), FileResource.file_type != SPREADSHEET_FILE_TYPE)
