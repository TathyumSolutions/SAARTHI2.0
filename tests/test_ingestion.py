"""
Unstructured-data ingestion: every file type the Files page accepts must
reach a loader (an uploaded .jpg used to fall through to TextLoader and fail
with "Error loading ..."). Model calls are stubbed - these tests cover
routing, normalisation and parsing, not the OpenAI models themselves.
"""
import email.message
import io
import mailbox

import pytest
from PIL import Image

from app.services import ingestion
from app.services.ingestion import IngestionError, load_file
from app.services.ingestion import document_loader, image_loader
from app.services.ingestion.file_types import ALLOWED_UPLOAD_EXTENSIONS, FILE_TYPE_EXTENSIONS, category_of

CONFIG = {"ingestion": {"images": {"max_image_dimension": 512}}}


@pytest.fixture
def vision_calls(monkeypatch):
    """Stubs the vision model; records the (width, height) it was sent."""
    calls = []

    def fake_describe(image_bytes, mime_type, **kwargs):
        with Image.open(io.BytesIO(image_bytes)) as img:
            calls.append(img.size)
        return "## Transcribed text\nLine 3 down 2 hrs"

    monkeypatch.setattr(image_loader, "describe_image", fake_describe)
    monkeypatch.setattr(document_loader, "describe_image", fake_describe)
    return calls


def test_every_upload_extension_has_a_loader():
    for category, exts in FILE_TYPE_EXTENSIONS.items():
        for ext in exts:
            assert category_of(f"file.{ext}") == category
            assert ingestion._loader_for(category) is not None
    assert {"jpg", "jpeg", "png"} <= ALLOWED_UPLOAD_EXTENSIONS


def test_jpg_goes_to_vision_model_not_text_loader(tmp_path, vision_calls):
    path = tmp_path / "Manuf.jpg"
    Image.new("RGB", (100, 50), "white").save(path)

    docs = load_file(str(path), CONFIG)

    assert docs[0].page_content.startswith("## Transcribed text")
    assert docs[0].metadata["chunk_type"] == "image_transcription"


def test_phone_photo_exif_rotation_is_applied_and_large_images_scaled(tmp_path, vision_calls):
    path = tmp_path / "photo.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # stored sideways, displayed rotated 90 degrees
    Image.new("RGB", (2000, 1000), "white").save(path, exif=exif)

    load_file(str(path), CONFIG)

    assert vision_calls == [(256, 512)]  # upright (portrait) and within max_image_dimension


def test_transparent_png_and_svg_are_readable(tmp_path, vision_calls):
    png = tmp_path / "alpha.png"
    Image.new("RGBA", (40, 40), (0, 0, 0, 0)).save(png)
    svg = tmp_path / "chart.svg"
    svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="50"><text x="5" y="20">Q3</text></svg>')

    assert load_file(str(png), CONFIG)
    assert load_file(str(svg), CONFIG)
    assert len(vision_calls) == 2


def test_not_really_an_image_gives_readable_error(tmp_path):
    path = tmp_path / "fake.jpg"
    path.write_text("not an image")
    with pytest.raises(IngestionError, match="not a readable image"):
        load_file(str(path), CONFIG)


def test_scanned_pdf_pages_are_transcribed(tmp_path, vision_calls):
    import pymupdf

    path = tmp_path / "scan.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page()  # no text layer, like a scanned page
        pdf.save(path)

    docs = load_file(str(path), CONFIG)

    assert docs[0].metadata["chunk_type"] == "scanned_page_transcription"
    assert len(vision_calls) == 1


def test_text_files_in_legacy_encodings_and_markdown(tmp_path):
    txt = tmp_path / "notes.txt"
    txt.write_bytes("Café €40".encode("cp1252"))
    md = tmp_path / "readme.md"
    md.write_text("# Safety\n\n- Wear helmets\n", encoding="utf-8")

    assert load_file(str(txt), CONFIG)[0].page_content == "Café €40"
    assert "Wear helmets" in load_file(str(md), CONFIG)[0].page_content


def _email(subject, body, subtype="plain"):
    msg = email.message.EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, "ops@example.com", "plant@example.com"
    msg.set_content(body, subtype=subtype)
    return msg


def test_eml_with_html_body_and_image_attachment(tmp_path, vision_calls):
    msg = _email("Plant news", "<p>Line 4 <b>completed</b></p><script>x()</script>", subtype="html")
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buffer, format="PNG")
    msg.add_attachment(buffer.getvalue(), maintype="image", subtype="png", filename="note.png")
    path = tmp_path / "news.eml"
    path.write_bytes(bytes(msg))

    docs = load_file(str(path), CONFIG)

    assert "Subject: Plant news" in docs[0].page_content
    assert "Line 4 completed" in docs[0].page_content
    assert "<p>" not in docs[0].page_content and "x()" not in docs[0].page_content
    assert "Attachments: note.png" in docs[0].page_content
    assert docs[1].metadata["chunk_type"] == "email_attachment"


def test_mbox_yields_one_document_per_message(tmp_path):
    path = tmp_path / "archive.mbox"
    box = mailbox.mbox(str(path))
    box.add(_email("First", "one"))
    box.add(_email("Second", "two"))
    box.flush()
    box.close()

    docs = load_file(str(path), CONFIG)

    assert [d.metadata["subject"] for d in docs] == ["First", "Second"]


def test_unsupported_and_legacy_types_give_readable_errors(tmp_path):
    doc = tmp_path / "old.doc"
    doc.write_bytes(b"\xd0\xcf\x11\xe0")
    other = tmp_path / "x.xyz"
    other.write_text("x")

    with pytest.raises(IngestionError, match="save the file as .docx"):
        load_file(str(doc), CONFIG)
    with pytest.raises(IngestionError, match="can't be processed"):
        load_file(str(other), CONFIG)
