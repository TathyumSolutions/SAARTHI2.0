"""
File type detection for the Files page's Process button.

Decides which processing engine a file goes to:

  - 'rag'   - documents (PDF, Word, text, Markdown): chunked and embedded
              into Qdrant by llm_service.process_to_embeddings().
  - 'excel' - spreadsheets (Excel, CSV): turned into one Parquet-backed
              DatabaseConnection per sheet and summarized - the same engine
              the Spreadsheet page uses.

The file's extension is only the starting claim. Its first bytes are
checked too, so a mislabeled file still lands in the right engine (e.g. an
.xlsx saved as .docx - both are ZIP containers - or a PDF renamed .txt),
and a file whose content matches no supported type is refused instead of
being fed to a loader that would fail or index garbage.
"""
from __future__ import annotations

import os
import zipfile
from dataclasses import dataclass

ENGINE_RAG = 'rag'
ENGINE_EXCEL = 'excel'

DOCUMENT_EXTENSIONS = {'pdf', 'docx', 'txt', 'md'}
SPREADSHEET_EXTENSIONS = {'xlsx', 'xls', 'csv'}
SUPPORTED_EXTENSIONS = DOCUMENT_EXTENSIONS | SPREADSHEET_EXTENSIONS

# FileResource.file_type for each engine (the Files page's type column).
FILE_TYPE_FOR_ENGINE = {ENGINE_RAG: 'documents', ENGINE_EXCEL: 'spreadsheets'}

_PDF_MAGIC = b'%PDF-'
_ZIP_MAGIC = b'PK\x03\x04'
_OLE_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'  # legacy .xls / .doc
_SNIFF_BYTES = 8192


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
        return FILE_TYPE_FOR_ENGINE.get(self.engine)


def extension_of(filename: str) -> str:
    return filename.rsplit('.', 1)[-1].lower() if filename and '.' in filename else ''


def engine_for_extension(ext: str) -> str | None:
    """The engine a file's extension claims - used at import time to label
    rows before their content has been inspected."""
    if ext in DOCUMENT_EXTENSIONS:
        return ENGINE_RAG
    if ext in SPREADSHEET_EXTENSIONS:
        return ENGINE_EXCEL
    return None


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


_LABELS = {
    'pdf': 'PDF document',
    'docx': 'Word document',
    'txt': 'Text file',
    'md': 'Markdown file',
    'xlsx': 'Excel workbook',
    'xls': 'Excel 97-2003 workbook',
    'csv': 'CSV file',
}


def _result(ext: str, reason: str = '') -> Detection:
    return Detection(engine_for_extension(ext), ext, _LABELS.get(ext, ext.upper()), reason)


def _unsupported(ext: str, reason: str) -> Detection:
    return Detection(None, ext, _LABELS.get(ext, (ext or 'unknown').upper()), reason)


def detect(path: str, filename: str | None = None) -> Detection:
    """Inspect the file at `path` (named `filename`, which defaults to the
    path's basename) and decide which engine processes it."""
    filename = filename or os.path.basename(path)
    claimed = extension_of(filename)

    try:
        with open(path, 'rb') as fh:
            head = fh.read(_SNIFF_BYTES)
    except OSError as e:
        return _unsupported(claimed, f'File could not be read: {e}')

    if head.startswith(_PDF_MAGIC):
        return _result('pdf', '' if claimed == 'pdf' else f'Content is a PDF, not .{claimed}.')

    if head.startswith(_ZIP_MAGIC):
        kind = _ooxml_kind(path)
        if kind:
            return _result(kind, '' if claimed == kind else f'Content is .{kind}, not .{claimed}.')
        return _unsupported(claimed, 'ZIP archive that is not a Word or Excel file.')

    if head.startswith(_OLE_MAGIC):
        # Legacy Office binary: only .xls has an engine (pandas/xlrd); a
        # legacy .doc has no supported RAG loader in this pipeline.
        if claimed == 'xls':
            return _result('xls')
        return _unsupported(claimed, 'Legacy Office (97-2003) file - only .xls is supported; save Word files as .docx.')

    if _looks_like_text(head):
        if claimed in ('txt', 'md', 'csv'):
            return _result(claimed)
        return _unsupported(claimed, f'Plain text content does not match .{claimed}.')

    return _unsupported(claimed, f'Unsupported file type .{claimed}.' if claimed else 'Unsupported file type.')
