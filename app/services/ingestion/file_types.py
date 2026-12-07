"""
Single source of truth for which file extensions each Unstructured Data
category accepts. Used by the upload route (validation), the upload page
(format hints / file picker filter) and the ingestion dispatcher (which
loader handles a file) so the three can never drift apart again.
"""

FILE_TYPE_EXTENSIONS = {
    "documents": ("pdf", "docx", "txt", "md"),
    "images": ("jpg", "jpeg", "png", "gif", "webp", "bmp", "tif", "tiff", "svg"),
    "videos": ("mp4", "avi", "mov", "mkv", "webm"),
    "audio": ("mp3", "wav", "flac", "m4a", "ogg", "aac"),
    "emails": ("eml", "msg", "mbox"),
}

# Formats the ingestion pipeline can read even though the Files page doesn't
# offer them for upload (e.g. legacy files already on disk).
_EXTRA_DOCUMENT_EXTENSIONS = ("doc", "rtf")

ALLOWED_UPLOAD_EXTENSIONS = frozenset(
    ext for exts in FILE_TYPE_EXTENSIONS.values() for ext in exts
)

# Excel/CSV are not ingestion (RAG) formats - Process sends them to the
# spreadsheet engine instead (see app/services/file_processing_service.py).
# They reach the Files page through its ZIP folder and SharePoint imports.
SPREADSHEET_EXTENSIONS = ("xlsx", "xls", "csv")

# Everything a ZIP folder or SharePoint import brings in.
IMPORTABLE_EXTENSIONS = ALLOWED_UPLOAD_EXTENSIONS | frozenset(SPREADSHEET_EXTENSIONS)


def extension_of(file_name):
    """Lower-case extension without the dot ('' if there is none)."""
    if not file_name or "." not in file_name:
        return ""
    return file_name.rsplit(".", 1)[1].lower()


def category_of(file_name):
    """Which category ('documents', 'images', ...) a file belongs to, by its
    extension, or None if no loader handles it."""
    ext = extension_of(file_name)
    if ext in _EXTRA_DOCUMENT_EXTENSIONS:
        return "documents"
    for category, exts in FILE_TYPE_EXTENSIONS.items():
        if ext in exts:
            return category
    return None
