"""
File type detection for the Files page's Process button.

Decides which processing engine a file goes to:

  - 'rag'   - everything the ingestion pipeline reads (documents, images,
              audio, video, email - see app/services/ingestion/): loaded,
              chunked and embedded into Qdrant by
              llm_service.process_to_embeddings().
  - 'excel' - spreadsheets (Excel, CSV): turned into one Parquet-backed
              DatabaseConnection per sheet and summarized - the same engine
              the Spreadsheet page uses.

Which extensions exist is defined once, in ingestion/file_types.py. The
extension is only the starting claim, though: the file's first bytes are
checked where the formats can be told apart, so a mislabeled file still
lands in the right engine (an .xlsx saved as .docx - both are ZIP
containers - or a PDF renamed .txt), and content that matches no supported
type is refused instead of fed to a loader that would fail or index garbage.
"""
from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass

from app.models.file_resource import SPREADSHEET_FILE_TYPE
from app.services.ingestion.file_types import (
    IMPORTABLE_EXTENSIONS,
    SPREADSHEET_EXTENSIONS,
    category_of,
    extension_of,
)

ENGINE_RAG = 'rag'
ENGINE_EXCEL = 'excel'

SUPPORTED_EXTENSIONS = IMPORTABLE_EXTENSIONS

_PDF_MAGIC = b'%PDF-'
_ZIP_MAGIC = b'PK\x03\x04'
_OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'  # legacy .xls / .doc, Outlook .msg
_SNIFF_BYTES = 8192

# Formats whose content can be recognised from their first bytes. Media
# and email files have too many container variants to sniff reliably, so
# they are trusted by extension and left to their ingestion loader.
_TEXT_EXTENSIONS = {'txt', 'md', 'csv'}

_LABELS = {
    'pdf': 'PDF document',
    'docx': 'Word document',
    'doc': 'Word 97-2003 document',
    'txt': 'Text file',
    'md': 'Markdown file',
    'rtf': 'Rich Text document',
    'xlsx': 'Excel workbook',
    'xls': 'Excel 97-2003 workbook',
    'csv': 'CSV file',
}
_CATEGORY_LABELS = {'images': 'Image', 'audio': 'Audio file', 'videos': 'Video', 'emails': 'Email archive'}


@dataclass(frozen=True)
class Detection:
    engine: str | None          # ENGINE_RAG, ENGINE_EXCEL, or None (unsupported)
    extension: str              # the extension the content actually matches
    label: str                  # human-readable kind, e.g. "Word document"
    reason: str = ''            # why it was refused / relabeled, if it was

    @property
    def supported(self) -> bool:
        return self.engine is not None

    @property
    def file_type(self) -> str | None:
        """FileResource.file_type for this file (the Files page's Type)."""
        if self.engine == ENGINE_EXCEL:
            return SPREADSHEET_FILE_TYPE
        if self.engine == ENGINE_RAG:
            return category_of(f'x.{self.extension}')
        return None


def engine_for_extension(ext: str) -> str | None:
    """The engine a file's extension claims - used at import time to label
    rows before their content has been inspected."""
    if ext in SPREADSHEET_EXTENSIONS:
        return ENGINE_EXCEL
    if category_of(f'x.{ext}'):
        return ENGINE_RAG
    return None


def file_type_for_extension(ext: str) -> str | None:
    """The Files-page file_type an extension claims, or None if unsupported."""
    if ext in SPREADSHEET_EXTENSIONS:
        return SPREADSHEET_FILE_TYPE
    return category_of(f'x.{ext}')


def _label(ext: str) -> str:
    if ext in _LABELS:
        return _LABELS[ext]
    category = category_of(f'x.{ext}')
    return f"{_CATEGORY_LABELS.get(category, 'File')} (.{ext})" if ext else 'File'


def _result(ext: str, claimed: str) -> Detection:
    reason = '' if ext == claimed else f'Content is .{ext}, not .{claimed}.'
    return Detection(engine_for_extension(ext), ext, _label(ext), reason)


def _unsupported(ext: str, reason: str) -> Detection:
    return Detection(None, ext, _label(ext), reason)


def _ooxml_kind(path: str) -> str | None:
    """'docx' / 'xlsx' for an Office Open XML package, else None."""
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
    except (zipfile.BadZipFile, OSError):
        return None
    if 'word/document.xml' in names:
        return 'docx'
    if 'xl/workbook.xml' in names:
        return 'xlsx'
    return None


def _looks_like_text(head: bytes) -> bool:
    if not head:
        return True
    if b'\x00' in head:
        return False
    try:
        head.decode('utf-8')
        return True
    except UnicodeDecodeError as e:
        # A multi-byte character cut off by the sniff window is still text.
        if e.start >= len(head) - 4:
            return True
    try:
        head.decode('cp1252')
        return True
    except UnicodeDecodeError:
        return False


def detect(path: str, filename: str | None = None) -> Detection:
    """Inspect the file at `path` (named `filename`, which defaults to the
    path's basename) and decide which engine processes it."""
    filename = filename or os.path.basename(path)
    claimed = extension_of(filename)

    if claimed not in SUPPORTED_EXTENSIONS and claimed not in ('doc', 'rtf'):
        return _unsupported(claimed, f'Unsupported file type .{claimed}.' if claimed else 'Unsupported file type.')

    try:
        with open(path, 'rb') as fh:
            head = fh.read(_SNIFF_BYTES)
    except OSError as e:
        return _unsupported(claimed, f'File could not be read: {e}')

    if head.startswith(_PDF_MAGIC):
        return _result('pdf', claimed)

    if head.startswith(_ZIP_MAGIC):
        kind = _ooxml_kind(path)
        if kind:
            return _result(kind, claimed)
        if claimed in ('docx', 'xlsx'):
            return _unsupported(claimed, f'This .{claimed} file is damaged or not really a .{claimed} file.')
        # Other ZIP-based formats (none of the sniffed ones) - trust the name.
        return _result(claimed, claimed) if claimed not in _TEXT_EXTENSIONS | {'pdf'} \
            else _unsupported(claimed, f'ZIP archive content does not match .{claimed}.')

    if head.startswith(_OLE_MAGIC):
        # Legacy Office binary: .xls goes to the spreadsheet engine; .doc and
        # Outlook .msg have ingestion loaders. Anything else is mislabeled.
        if claimed in ('xls', 'doc', 'msg'):
            return _result(claimed, claimed)
        return _unsupported(claimed, f'Legacy Office (97-2003) content does not match .{claimed}.')

    if claimed in _TEXT_EXTENSIONS or claimed in ('pdf', 'docx', 'xlsx', 'xls'):
        # Formats with a recognisable signature: no signature found above,
        # so only plain text is left.
        if _looks_like_text(head) and claimed in _TEXT_EXTENSIONS:
            return _result(claimed, claimed)
        return _unsupported(claimed, f'The content does not match .{claimed}.')

    # Images, audio, video, email, RTF: trusted by extension.
    return _result(claimed, claimed)
