"""
The OpenAI (GPT) models Saarthi uses, read from the environment (.env).

No GPT model name is written anywhere else in the code, so moving to a new
model - e.g. when OpenAI retires one - is a .env change plus a restart:

    OPENAI_MODEL             main model: SQL generation and other hard steps
    OPENAI_MINI_MODEL        small/fast model: routing, summaries, metadata
    OPENAI_REASONING_EFFORT  optional; needed by models that reject the
                             temperature setting unless it is "none"

If only one of the two models is set, it is used for both.
"""
import os
import re
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

_OPENAI_NAME_PATTERN = re.compile(r"^(gpt-|chatgpt|o\d)|openai")


class OpenAIModelNotConfigured(RuntimeError):
    """Neither OPENAI_MODEL nor OPENAI_MINI_MODEL is set."""


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def is_openai_configured() -> bool:
    return bool(_env("OPENAI_MODEL") or _env("OPENAI_MINI_MODEL"))


def _require(value: str) -> str:
    if not value:
        raise OpenAIModelNotConfigured(
            "No OpenAI model is configured. Set OPENAI_MODEL and "
            "OPENAI_MINI_MODEL in .env (see .env.example) and restart."
        )
    return value


def openai_model() -> str:
    """The main GPT model."""
    return _require(_env("OPENAI_MODEL") or _env("OPENAI_MINI_MODEL"))


def openai_mini_model() -> str:
    """The small/fast GPT model."""
    return _require(_env("OPENAI_MINI_MODEL") or _env("OPENAI_MODEL"))


def _is_env_model(model_name: str) -> bool:
    name = model_name.lower()
    return bool(name) and name in (_env("OPENAI_MODEL").lower(), _env("OPENAI_MINI_MODEL").lower())


def is_openai_model_name(model_name: Optional[str]) -> bool:
    """True for an OpenAI model id without a provider prefix: one set in
    .env, or anything named like an OpenAI model."""
    name = str(model_name or "").strip().lower()
    if not name or "://" in name:
        return False
    return _is_env_model(name) or bool(_OPENAI_NAME_PATTERN.search(name))


def openai_display_name(model_name: str) -> str:
    """Readable name for the UI: "gpt-4o-mini" -> "GPT-4o Mini"."""
    prefix, _, rest = model_name.partition("-")
    if prefix.lower() != "gpt" or not rest:
        return model_name
    version, *words = rest.split("-")
    return " ".join([f"GPT-{version}", *(word.capitalize() for word in words)])


def openai_chat_model(model_name: str, *, temperature: float, api_key: Optional[str]):
    """ChatOpenAI client for `model_name`.

    OPENAI_REASONING_EFFORT applies only to the models set in .env: a model
    a user configured separately may not support it. With any effort other
    than "none", temperature is left out because reasoning models reject it.
    """
    from langchain_openai import ChatOpenAI

    kwargs = {"model": model_name, "openai_api_key": api_key}
    effort = _env("OPENAI_REASONING_EFFORT").lower() if _is_env_model(model_name) else ""
    if effort:
        kwargs["reasoning_effort"] = effort
    if effort in ("", "none"):
        kwargs["temperature"] = temperature
    return ChatOpenAI(**kwargs)
