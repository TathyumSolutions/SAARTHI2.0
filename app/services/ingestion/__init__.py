"""
Turns any uploaded Unstructured Data file into LangChain Documents ready
for chunking and embedding. One loader module per file family:

    documents -> document_loader (PDF incl. scanned/handwritten pages, DOCX, TXT, MD, RTF)
    images    -> image_loader    (vision-model transcription, handwriting included)
    audio     -> audio_loader    (speech-to-text)
    videos    -> video_loader    (speech-to-text + key-frame descriptions)
    emails    -> email_loader    (EML, MSG, MBOX, plus readable attachments)

Every failure a user can act on is raised as IngestionError with a
readable message.
"""
from .errors import IngestionError
from .file_types import ALLOWED_UPLOAD_EXTENSIONS, FILE_TYPE_EXTENSIONS, category_of, extension_of


def _loader_for(category):
    if category == "documents":
        from .document_loader import load_document
        return load_document
    if category == "images":
        from .image_loader import load_image
        return load_image
    if category == "audio":
        from .audio_loader import load_audio
        return load_audio
    if category == "videos":
        from .video_loader import load_video
        return load_video
    if category == "emails":
        from .email_loader import load_email
        return load_email
    return None


def load_file(file_path, config):
    """Documents extracted from `file_path`, chosen by its extension.
    Raises IngestionError if the type is unsupported or nothing readable
    was found."""
    loader = _loader_for(category_of(file_path))
    if loader is None:
        raise IngestionError(f"Files of type '.{extension_of(file_path)}' can't be processed.")
    documents = [d for d in loader(file_path, config) if (d.page_content or "").strip()]
    if not documents:
        raise IngestionError("No readable text was found in this file.")
    return documents


__all__ = [
    "ALLOWED_UPLOAD_EXTENSIONS",
    "FILE_TYPE_EXTENSIONS",
    "IngestionError",
    "category_of",
    "extension_of",
    "load_file",
]
