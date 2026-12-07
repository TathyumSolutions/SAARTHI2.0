"""
Bringing files into the Files page from sources other than a single local
upload: a ZIP folder, or files picked from SharePoint.

Every imported file becomes an ordinary FileResource row (status
'uploaded'), exactly like a local upload - nothing is processed here.
Pressing Process later inspects each file's real type and sends it to the
RAG engine or the Excel engine (see file_processing_service.py).

Importable types are ingestion/file_types.py's IMPORTABLE_EXTENSIONS:
every Files-page category plus Excel/CSV.

ZIP archives are untrusted input, so extraction never uses extractall():
each member is read individually through a size-capped stream, paths are
flattened to a safe basename (no zip-slip), and archive-wide limits stop
zip bombs before they fill the disk.
"""
from __future__ import annotations

import os
import posixpath
import tempfile
import zipfile
from dataclasses import dataclass, field

from werkzeug.datastructures import FileStorage

from app.models.file_resource import SOURCE_ZIP
from app.services.file_type_detection import (
    SUPPORTED_EXTENSIONS,
    extension_of,
    file_type_for_extension,
)

MAX_ZIP_MEMBERS = 500                     # files considered per archive
MAX_MEMBER_BYTES = 100 * 1024 * 1024      # same cap as a single local upload
MAX_ARCHIVE_UNCOMPRESSED = 500 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200               # larger than this looks like a zip bomb
_SPOOL_IN_MEMORY = 8 * 1024 * 1024
_CHUNK = 1024 * 1024


@dataclass
class ImportReport:
    imported: list = field(default_factory=list)   # FileResource.to_dict() rows
    skipped: list = field(default_factory=list)    # {'name': ..., 'reason': ...}

    def skip(self, name, reason):
        self.skipped.append({'name': name, 'reason': reason})

    def to_dict(self):
        return {'files': self.imported, 'skipped': self.skipped}


def file_type_for_name(filename: str) -> str | None:
    """The Files-page file_type a name claims (documents, images, ...,
    spreadsheets), or None when no engine handles that extension."""
    return file_type_for_extension(extension_of(filename))


def save_imported_file(user, filename, stream, *, source, source_ref=None, description=None):
    """Saves one imported file (a binary stream) as a FileResource through
    the same path as a local upload. Raises ValueError (safe to show) for a
    disallowed or dangerous file."""
    from app.routes.upload_routes import save_unstructured_upload

    file_type = file_type_for_name(filename)
    if not file_type:
        raise ValueError(f"'{filename}' is not a supported type ({', '.join(sorted(SUPPORTED_EXTENSIONS))}).")
    storage = FileStorage(stream=stream, filename=filename)
    return save_unstructured_upload(
        user, storage, file_type, description=description,
        source=source, source_ref=source_ref,
    )


def _skip_reason(info: zipfile.ZipInfo, base: str) -> str | None:
    """Why a ZIP member is not imported, or None to import it. Silent
    skips (folders, OS metadata) return ''."""
    parts = info.filename.replace('\\', '/').split('/')
    if info.is_dir() or not base:
        return ''
    if '__MACOSX' in parts or base.startswith('.') or base.startswith('~$') or base == 'Thumbs.db':
        return ''
    if info.flag_bits & 0x1:
        return 'Password-protected files are not supported.'
    ext = extension_of(base)
    if ext == 'zip':
        return 'Nested ZIP archives are not extracted - upload them separately.'
    if ext not in SUPPORTED_EXTENSIONS:
        return f"Unsupported type{' .' + ext if ext else ''} - supported: {', '.join(sorted(SUPPORTED_EXTENSIONS))}."
    if info.file_size > MAX_MEMBER_BYTES:
        return f'Larger than {MAX_MEMBER_BYTES // (1024 * 1024)} MB.'
    if info.compress_size and info.file_size / info.compress_size > MAX_COMPRESSION_RATIO:
        return 'Compression ratio is too high (possible zip bomb).'
    return None


def _read_member(zf: zipfile.ZipFile, info: zipfile.ZipInfo):
    """The member's bytes in a spooled temp file, capped at
    MAX_MEMBER_BYTES regardless of what the archive header claims."""
    spool = tempfile.SpooledTemporaryFile(max_size=_SPOOL_IN_MEMORY)
    written = 0
    with zf.open(info) as src:
        while True:
            chunk = src.read(_CHUNK)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_MEMBER_BYTES:
                spool.close()
                raise ValueError(f'Larger than {MAX_MEMBER_BYTES // (1024 * 1024)} MB.')
            spool.write(chunk)
    spool.seek(0)
    return spool, written


def import_zip(user, archive, archive_name, description=None) -> ImportReport:
    """Extracts every supported file from a ZIP (`archive` is a seekable
    binary stream) into its own FileResource. Raises ValueError (safe to
    show) if the archive itself is unusable."""
    report = ImportReport()
    try:
        zf = zipfile.ZipFile(archive)
    except zipfile.BadZipFile:
        raise ValueError(f"'{archive_name}' is not a valid ZIP archive.")

    with zf:
        members = zf.infolist()
        file_members = [m for m in members if not m.is_dir()]
        if len(file_members) > MAX_ZIP_MEMBERS:
            raise ValueError(f"'{archive_name}' has {len(file_members)} files - the limit is {MAX_ZIP_MEMBERS} per archive.")

        total = 0
        for info in members:
            inner_path = info.filename.replace('\\', '/')
            base = posixpath.basename(inner_path.rstrip('/'))
            reason = _skip_reason(info, base)
            if reason == '':
                continue
            if reason:
                report.skip(inner_path, reason)
                continue
            if total + info.file_size > MAX_ARCHIVE_UNCOMPRESSED:
                report.skip(inner_path, f'Archive exceeds {MAX_ARCHIVE_UNCOMPRESSED // (1024 * 1024)} MB uncompressed - remaining files skipped.')
                continue

            try:
                stream, size = _read_member(zf, info)
            except (ValueError, zipfile.BadZipFile, RuntimeError, OSError) as e:
                report.skip(inner_path, str(e) or 'Could not be extracted.')
                continue
            total += size

            try:
                with stream:
                    resource = save_imported_file(
                        user, base, stream, source=SOURCE_ZIP,
                        source_ref=f'{archive_name}/{inner_path}', description=description,
                    )
            except ValueError as e:
                report.skip(inner_path, str(e))
                continue
            report.imported.append(resource.to_dict())

    if not report.imported and not report.skipped:
        raise ValueError(f"'{archive_name}' is empty.")
    return report


def safe_archive_name(filename: str) -> str:
    return os.path.basename((filename or 'archive.zip').replace('\\', '/'))
