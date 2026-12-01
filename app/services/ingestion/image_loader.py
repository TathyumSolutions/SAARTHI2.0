"""
Images (photos, scans, handwritten notes, screenshots, SVG graphics) ->
text, via a vision model that transcribes the text in the image and
describes the rest. Images are normalised first: phone-photo EXIF rotation
is applied (a sideways photo of a handwritten page is much harder to read),
transparency is flattened, and very large images are scaled down so the
request stays small and fast.
"""
import io
import os

from langchain_core.documents import Document

from .errors import IngestionError
from .openai_media import describe_image

DEFAULT_MAX_DIMENSION = 2048


def _render_svg(file_path, max_dim):
    import pymupdf  # renders SVG natively, no extra system libraries needed

    try:
        with pymupdf.open(file_path) as svg:
            page = svg[0]
            longest = max(page.rect.width, page.rect.height) or 1
            zoom = min(max_dim / longest, 4.0)
            pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
            return pix.tobytes("png"), "image/png"
    except Exception as e:
        raise IngestionError(f"Could not render the SVG image: {e}") from e


def _flatten_to_rgb(img):
    from PIL import Image

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img.convert("RGB")


def _encode_raster(file_path, max_dim):
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(file_path) as img:
            img.seek(0)  # first frame of an animated GIF / multi-page TIFF
            img = ImageOps.exif_transpose(img)
            img = _flatten_to_rgb(img)
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            img.save(buffer, format="JPEG", quality=90)
            return buffer.getvalue(), "image/jpeg"
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as e:
        raise IngestionError(f"This file is not a readable image: {e}") from e


def prepare_image(file_path, max_dim=DEFAULT_MAX_DIMENSION):
    """Returns (bytes, mime_type) ready to send to the vision model."""
    if file_path.lower().endswith(".svg"):
        return _render_svg(file_path, max_dim)
    return _encode_raster(file_path, max_dim)


def load_image(file_path, config):
    images_cfg = (config.get("ingestion", {}) or {}).get("images", {}) or {}
    image_bytes, mime_type = prepare_image(
        file_path, int(images_cfg.get("max_image_dimension", DEFAULT_MAX_DIMENSION))
    )
    text = describe_image(image_bytes, mime_type, model=images_cfg.get("vision_model"))
    if not text:
        raise IngestionError("The vision model returned no text for this image.")
    return [Document(
        page_content=text,
        metadata={"source": os.path.basename(file_path), "chunk_type": "image_transcription"},
    )]
