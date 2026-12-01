"""
Video -> spoken-word transcript plus vision-model descriptions of a few
evenly spaced frames (so slides, whiteboards and on-screen text are
searchable too, and silent videos still produce content).
"""
import os
import tempfile

from langchain_core.documents import Document

from .audio_loader import transcribe_media
from .errors import IngestionError
from .image_loader import prepare_image
from .media_tools import extract_frame, ffmpeg_available, format_timestamp, has_stream, probe_duration
from .openai_media import describe_image

DEFAULT_FRAME_COUNT = 4
# Mean per-pixel difference (0-255) on a tiny greyscale thumbnail below which
# a frame counts as "the same picture" as the last one described - e.g. a
# static slide or a talking head - and isn't sent to the vision model again.
_SAME_FRAME_THRESHOLD = 6.0

FRAME_PROMPT = (
    "This is a still frame from a video in a company knowledge base. Transcribe any visible "
    "text exactly (slides, captions, whiteboard, handwriting - write [illegible] where unreadable), "
    "then describe in 2-3 sentences what the frame shows. Reply 'No significant content' if the "
    "frame is blank or a transition."
)


def _frame_signature(frame_path):
    from PIL import Image

    with Image.open(frame_path) as img:
        return list(img.convert("L").resize((16, 16)).getdata())


def _looks_same(a, b):
    return a is not None and b is not None and sum(abs(x - y) for x, y in zip(a, b)) / len(a) < _SAME_FRAME_THRESHOLD


def _frame_documents(file_path, config):
    ingestion_cfg = config.get("ingestion", {}) or {}
    video_cfg = ingestion_cfg.get("videos", {}) or {}
    images_cfg = ingestion_cfg.get("images", {}) or {}
    frame_count = int(video_cfg.get("frame_count", DEFAULT_FRAME_COUNT))
    if frame_count <= 0 or not has_stream(file_path, "v"):
        return []

    duration = probe_duration(file_path)
    # Frames at 1/(n+1), 2/(n+1), ... of the way through - skips the
    # (often black) very first and last frames.
    times = [duration * (i + 1) / (frame_count + 1) for i in range(frame_count)] if duration else [0.0]
    source = os.path.basename(file_path)
    max_dim = int(images_cfg.get("max_image_dimension", 2048))

    documents = []
    last_signature = None
    with tempfile.TemporaryDirectory(prefix="saarthi_frames_") as tmp:
        for index, at in enumerate(times):
            frame_path = os.path.join(tmp, f"frame_{index}.png")
            if not extract_frame(file_path, at, frame_path):
                continue
            signature = _frame_signature(frame_path)
            if _looks_same(signature, last_signature):
                continue
            last_signature = signature
            image_bytes, mime = prepare_image(frame_path, max_dim)
            text = describe_image(image_bytes, mime, model=images_cfg.get("vision_model"),
                                  prompt=FRAME_PROMPT, purpose="ingestion.video_frame")
            if text and "no significant content" not in text.lower():
                documents.append(Document(
                    page_content=f"[Video frame at {format_timestamp(at)}]\n{text}",
                    metadata={"source": source, "chunk_type": "video_frame", "start_seconds": int(at)},
                ))
    return documents


def load_video(file_path, config):
    if not ffmpeg_available():
        raise IngestionError("ffmpeg is not installed on the server, so video files can't be processed.")

    video_cfg = (config.get("ingestion", {}) or {}).get("videos", {}) or {}
    documents = []
    if video_cfg.get("transcribe_audio", True):
        documents.extend(transcribe_media(file_path, config, chunk_type="video_transcript"))
    documents.extend(_frame_documents(file_path, config))
    if not documents:
        raise IngestionError("No speech or readable content could be found in this video.")
    return documents
