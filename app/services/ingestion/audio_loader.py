"""
Audio (and the audio track of a video) -> transcript Documents, one per
time segment so each chunk keeps a timestamp a user can jump to.
"""
import os
import tempfile

from langchain_core.documents import Document

from .errors import IngestionError
from .media_tools import ffmpeg_available, format_timestamp, has_stream, is_silent, split_audio
from .openai_media import transcribe_audio

DEFAULT_SEGMENT_SECONDS = 600
# What the transcription API accepts directly - used only when ffmpeg is
# missing and the file can't be converted first.
_API_NATIVE_EXTENSIONS = {".mp3", ".mp4", ".mpeg", ".mpga", ".m4a", ".wav", ".webm", ".flac", ".ogg", ".oga"}
_API_MAX_BYTES = 25 * 1024 * 1024


def transcribe_media(file_path, config, *, chunk_type):
    """Transcript Documents for the audio in `file_path` ([] if the file has
    no audio track or no speech)."""
    audio_cfg = (config.get("ingestion", {}) or {}).get("audio", {}) or {}
    model = audio_cfg.get("transcription_model")
    segment_seconds = int(audio_cfg.get("segment_seconds", DEFAULT_SEGMENT_SECONDS))
    source = os.path.basename(file_path)

    if not ffmpeg_available():
        ext = os.path.splitext(file_path)[-1].lower()
        if ext not in _API_NATIVE_EXTENSIONS or os.path.getsize(file_path) > _API_MAX_BYTES:
            raise IngestionError("ffmpeg is not installed on the server, so this media file can't be converted for transcription.")
        text = transcribe_audio(file_path, model=model)
        return [Document(page_content=text, metadata={"source": source, "chunk_type": chunk_type})] if text else []

    if not has_stream(file_path, "a"):
        return []

    documents = []
    with tempfile.TemporaryDirectory(prefix="saarthi_audio_") as tmp:
        for index, piece in enumerate(split_audio(file_path, tmp, segment_seconds)):
            if is_silent(piece):
                continue
            text = transcribe_audio(piece, model=model)
            if not text:
                continue
            start = index * segment_seconds
            documents.append(Document(
                page_content=f"[Transcript from {format_timestamp(start)}]\n{text}",
                metadata={"source": source, "chunk_type": chunk_type, "start_seconds": start},
            ))
    return documents


def load_audio(file_path, config):
    documents = transcribe_media(file_path, config, chunk_type="audio_transcript")
    if not documents:
        raise IngestionError("No speech could be found in this audio file.")
    return documents
