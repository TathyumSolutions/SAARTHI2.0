"""
Text documents (PDF, Word, plain text, Markdown, RTF) -> LangChain Documents.

Scanned PDFs (including handwritten pages) have no text layer, so any page
that comes back (nearly) empty is rendered to an image and read by the
vision model instead - see `scanned_pdf` in rag_config.yaml.
"""
import os

from langchain_core.documents import Document

from .errors import IngestionError
from .openai_media import describe_image

_TEXT_ENCODINGS = ("utf-8-sig", "cp1252", "latin-1")


def _load_plain_text(file_path):
    """.txt / .md, in whatever encoding the file was saved with. Markdown is
    kept as-is: its headings and lists are useful context for retrieval."""
    with open(file_path, "rb") as fh:
        raw = fh.read()
    for encoding in _TEXT_ENCODINGS:
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    return [Document(page_content=text, metadata={"source": os.path.basename(file_path)})]


def _ocr_scanned_pdf_pages(file_path, documents, config):
    """Replaces the text of pages without a text layer by a vision-model
    transcription of the rendered page."""
    import pymupdf

    ingestion_cfg = config.get("ingestion", {}) or {}
    scan_cfg = ingestion_cfg.get("scanned_pdf", {}) or {}
    if not scan_cfg.get("ocr_pages_without_text", True):
        return documents

    min_chars = int(scan_cfg.get("min_text_chars_per_page", 20))
    max_pages = int(scan_cfg.get("max_pages", 50))
    max_dim = int((ingestion_cfg.get("images", {}) or {}).get("max_image_dimension", 2048))
    model = (ingestion_cfg.get("images", {}) or {}).get("vision_model")

    empty_pages = [i for i, d in enumerate(documents) if len((d.page_content or "").strip()) < min_chars]
    if not empty_pages:
        return documents
    if len(empty_pages) > max_pages:
        print(f"⚠️ [RAG] {len(empty_pages)} scanned pages in {file_path}; only the first {max_pages} are read.")
        empty_pages = empty_pages[:max_pages]

    with pymupdf.open(file_path) as pdf:
        for index in empty_pages:
            page = pdf[index]
            longest = max(page.rect.width, page.rect.height) or 1
            zoom = min(max_dim / longest, 4.0)
            png = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")
            documents[index].page_content = describe_image(
                png, "image/png", model=model, purpose="ingestion.scanned_pdf_page"
            )
            documents[index].metadata["chunk_type"] = "scanned_page_transcription"
    return documents


def load_document(file_path, config):
    from langchain_community.document_loaders import (
        Docx2txtLoader,
        PyMuPDFLoader,
        UnstructuredRTFLoader,
    )

    ext = os.path.splitext(file_path)[-1].lower()
    if ext == ".pdf":
        return _ocr_scanned_pdf_pages(file_path, PyMuPDFLoader(file_path).load(), config)
    if ext == ".docx":
        return Docx2txtLoader(file_path).load()
    if ext == ".doc":
        raise IngestionError("Legacy .doc files can't be read - please save the file as .docx and upload it again.")
    if ext == ".rtf":
        return UnstructuredRTFLoader(file_path).load()
    return _load_plain_text(file_path)
