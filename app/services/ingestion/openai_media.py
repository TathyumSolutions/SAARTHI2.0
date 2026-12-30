"""
OpenAI calls used to turn media into text: a vision model that transcribes
images (printed and handwritten text alike) and a speech-to-text model for
audio. Both are recorded in the LLM Calls log like every other model call.
"""
import base64
import os
import time

from langchain_core.messages import HumanMessage

from app.services.llm_call_logger import record_llm_call, tracked_invoke
from app.services.openai_models import OpenAIModelNotConfigured, openai_chat_model, openai_model
from .errors import IngestionError

IMAGE_TRANSCRIPTION_PROMPT = (
    "You are digitising an image for a company knowledge base.\n"
    "1. Under the heading 'Transcribed text', transcribe ALL text visible in the image "
    "exactly as written - printed or handwritten - keeping the original line breaks and "
    "reading order. Write tables as markdown tables and form fields as 'Label: value'. "
    "Write [illegible] for any word you cannot read; never guess or invent content. "
    "If there is no text at all, write 'No text'.\n"
    "2. Under the heading 'Description', describe in 2-3 sentences what the image is "
    "(e.g. handwritten note, invoice, whiteboard, chart, photo) and any data, numbers or "
    "details a business user would need that the transcription does not already cover."
)


def _require_api_key():
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        raise IngestionError(
            "Reading images, audio and video needs an OpenAI API key - set OPENAI_API_KEY in the .env file."
        )
    return key


def describe_image(image_bytes, mime_type, *, model=None, prompt=None, purpose="ingestion.image_transcription"):
    """Returns the vision model's transcription + description of one image."""
    api_key = _require_api_key()
    try:
        model = model or openai_model()
    except OpenAIModelNotConfigured as e:
        raise IngestionError(str(e)) from e
    llm = openai_chat_model(model, temperature=0, api_key=api_key)
    b64 = base64.b64encode(image_bytes).decode("ascii")
    message = HumanMessage(content=[
        {"type": "text", "text": prompt or IMAGE_TRANSCRIPTION_PROMPT},
        {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}", "detail": "high"}},
    ])
    try:
        response = tracked_invoke(llm, [message], purpose=purpose, model_name=model, provider="openai")
    except Exception as e:
        raise IngestionError(f"The vision model ({model}) could not read this image: {e}") from e
    return (response.content or "").strip()


def transcribe_audio(file_path, *, model=None, purpose="ingestion.audio_transcription"):
    """Speech-to-text for one audio file (must be under OpenAI's 25 MB limit)."""
    from openai import OpenAI

    if not model:
        raise IngestionError("No transcription model is set - add ingestion.audio.transcription_model in rag_config.yaml.")
    client = OpenAI(api_key=_require_api_key())
    start = time.monotonic()
    try:
        with open(file_path, "rb") as fh:
            result = client.audio.transcriptions.create(model=model, file=fh, response_format="json")
    except Exception as e:
        record_llm_call(
            purpose=purpose, model_name=model, provider="openai",
            prompt_text=f"[audio] {os.path.basename(file_path)}",
            duration_ms=int((time.monotonic() - start) * 1000), status="error", error_message=str(e),
        )
        raise IngestionError(f"The transcription model ({model}) could not transcribe this audio: {e}") from e

    text = (getattr(result, "text", "") or "").strip()
    usage = getattr(result, "usage", None)
    record_llm_call(
        purpose=purpose, model_name=model, provider="openai",
        prompt_text=f"[audio] {os.path.basename(file_path)}", response_text=text,
        prompt_tokens=getattr(usage, "input_tokens", None),
        completion_tokens=getattr(usage, "output_tokens", None),
        total_tokens=getattr(usage, "total_tokens", None),
        duration_ms=int((time.monotonic() - start) * 1000), status="success",
    )
    return text
