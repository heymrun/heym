"""One picture from an image model, whichever provider serves it.

Chat describes a picture once; Google, OpenAI, OpenRouter and OpenAI-compatible gateways each want
its shape and its source pictures in their own fields. The requests themselves are the LLM node's.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
from openai import APIStatusError, OpenAIError

from app.db.models import CredentialType
from app.services.google_endpoint import llm_base_url
from app.services.image_input import load_image_bytes, sniff_image_type
from app.services.image_models import is_openrouter_base_url
from app.services.llm_service import LLMService
from app.services.llm_trace import LLMTraceContext

logger = logging.getLogger(__name__)

ASPECT_RATIOS = ("1:1", "3:2", "2:3", "4:3", "3:4", "16:9", "9:16")
MAX_PROMPT_CHARS = 8_000
# Google answers 429 on its image models for some seconds at a time.
RETRY_SECONDS = (5.0, 10.0, 20.0)
ATTEMPTS = len(RETRY_SECONDS) + 1
_BUSY = frozenset({429, 500, 502, 503})
_GOOGLE_ERROR = "Google API error: "
_NO_PICTURE = "The model answered without a picture. Describe the picture in more detail."


class PictureError(Exception):
    """No picture was made; the message is for the user."""

    def __init__(self, message: str, *, busy: bool = False) -> None:
        super().__init__(message)
        self.busy = busy


@dataclass(frozen=True)
class MadePicture:
    """The picture's bytes, or only what the model said instead of drawing."""

    data: bytes
    mime: str
    text: str = ""


async def make_picture(
    credential_type: CredentialType,
    config: Mapping[str, Any],
    *,
    model: str,
    prompt: str,
    pictures: Sequence[str] = (),
    aspect_ratio: str | None = None,
    trace_context: LLMTraceContext | None = None,
    on_retry: Callable[[int], None] | None = None,
) -> MadePicture:
    """Draw ``prompt``, starting from ``pictures`` (data URLs) when there are any.

    A provider that is busy is asked again, up to ``ATTEMPTS`` times.

    Raises:
        PictureError: with the provider's own message.
    """
    base_url = llm_base_url(credential_type, config)
    service = LLMService(
        credential_type,
        str(config.get("api_key") or ""),
        base_url,
        trace_context=trace_context,
    )
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return await _draw(service, base_url, model, prompt, list(pictures), aspect_ratio)
        except PictureError as exc:
            if not exc.busy or attempt == ATTEMPTS:
                raise
            logger.info("Image model %s is busy; attempt %s of %s", model, attempt, ATTEMPTS)
            if on_retry is not None:
                on_retry(attempt + 1)
            await asyncio.sleep(RETRY_SECONDS[attempt - 1])
    raise PictureError(_NO_PICTURE)


async def _draw(
    service: LLMService,
    base_url: str | None,
    model: str,
    prompt: str,
    pictures: list[str],
    aspect_ratio: str | None,
) -> MadePicture:
    try:
        if service.credential_type == CredentialType.google:
            result = (
                await service.execute_image_edit(model, prompt, pictures, aspect_ratio=aspect_ratio)
                if pictures
                else await service.execute_image_generation(
                    model, prompt, aspect_ratio=aspect_ratio
                )
            )
        elif is_openrouter_base_url(base_url):
            # One endpoint for both: source pictures are references, not an edit call.
            extra: dict[str, Any] = {}
            if aspect_ratio:
                extra["aspect_ratio"] = aspect_ratio
            if pictures:
                extra["input_references"] = [
                    {"type": "image_url", "image_url": {"url": picture}} for picture in pictures
                ]
            result = await service.execute_image_generation(
                model, prompt, size="", extra_body=extra or None
            )
        else:
            size = _openai_size(model, aspect_ratio)
            result = (
                await service.execute_image_edit(model, prompt, pictures, size=size)
                if pictures
                else await service.execute_image_generation(model, prompt, size=size)
            )
    except APIStatusError as exc:
        raise PictureError(_api_message(exc), busy=exc.status_code in _BUSY) from exc
    except httpx.TimeoutException as exc:
        raise PictureError("The image model took too long to answer.") from exc
    except (OpenAIError, httpx.HTTPError, ValueError) as exc:
        raise PictureError(str(exc) or "The image model could not be reached.") from exc
    return await _picture_of(result, prompt)


def _openai_size(model: str, aspect_ratio: str | None) -> str:
    """OpenAI's images endpoint takes pixels; empty leaves the size to the model."""
    if aspect_ratio is None:
        return ""
    width, height = (int(side) for side in aspect_ratio.split(":"))
    if width == height:
        return "1024x1024"
    long_side = "1792" if "dall-e-3" in model.lower() else "1536"
    return f"{long_side}x1024" if width > height else f"1024x{long_side}"


async def _picture_of(result: Mapping[str, Any], prompt: str) -> MadePicture:
    image = str(result.get("image") or "")
    text = str(result.get("text") or "")
    said = "" if text == prompt else text.strip()
    if not image:
        error = str(result.get("error") or "")
        if error.startswith(_GOOGLE_ERROR):
            raise _google_error(error)
        if said:
            return MadePicture(b"", "", said)
        raise PictureError(_NO_PICTURE)
    try:
        data, _mime = await asyncio.to_thread(
            load_image_bytes, image, subject="Address of the generated picture"
        )
    except (httpx.HTTPError, ValueError) as exc:
        raise PictureError(f"The generated picture could not be loaded: {exc}") from exc
    # What the provider calls it is not trusted: Drive serves the file with this type.
    mime = sniff_image_type(data)
    if mime is None:
        raise PictureError("The model answered with a file that is not a PNG, JPEG, WebP or GIF.")
    return MadePicture(data, mime, said)


def _google_error(error: str) -> PictureError:
    """`Google API error: <status> - <body>` as Google's own sentence."""
    status, _, body = error.removeprefix(_GOOGLE_ERROR).partition(" - ")
    try:
        message = str(json.loads(body)["error"]["message"])
    except (ValueError, KeyError, TypeError):
        message = body[:300]
    return PictureError(
        f"Google answered {status}: {message}", busy=status.isdigit() and int(status) in _BUSY
    )


def _api_message(exc: APIStatusError) -> str:
    body = exc.body if isinstance(exc.body, dict) else {}
    nested = body.get("error") if isinstance(body.get("error"), dict) else body
    message = str(nested.get("message") or exc.message)
    return f"The provider answered {exc.status_code}: {message[:500]}"
