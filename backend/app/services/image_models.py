"""Which models draw pictures.

Providers do not mark image models in their model lists, so a model is recognised by its name:
Gemini Nano Banana and the other Gemini image models, GPT Image, FLUX, Seedream and so on.
"""

from __future__ import annotations

import re
from urllib.parse import urlsplit

_DRAWS = re.compile(
    r"(?:^|[^a-z])(?:image|imagen|imagine|nano-?banana|dall-?e|flux|seedream|riverflow|recraft"
    r"|ideogram|stable-?diffusion|sdxl|krea|photon|playground-v)(?:$|[^a-z])"
)
# They carry "image" or a family name too, but take pictures in, or make something else.
_OTHER_TASK = re.compile(r"embed|video|rerank|caption|classif|to-text|vision|audio|tts")
# GPT models with a built-in image tool: they chat and call `generate_image` themselves.
_ALSO_CHATS = re.compile(r"(?:^|[/:])gpt-\d[\d.]*-image")


def is_image_model(model_id: str) -> bool:
    """Whether the model makes pictures, by its name."""
    name = model_id.lower()
    return _DRAWS.search(name) is not None and _OTHER_TASK.search(name) is None


def only_draws(model_id: str) -> bool:
    """An image model that is no chat model, such as Gemini Nano Banana 3.

    Gemini's image models refuse tools, or draw into an answer that a chat cannot show.
    """
    return is_image_model(model_id) and _ALSO_CHATS.search(model_id.lower()) is None


def is_openrouter_base_url(base_url: str | None) -> bool:
    """OpenRouter has its own fields for pictures on the images endpoint."""
    try:
        hostname = (urlsplit(str(base_url or "")).hostname or "").rstrip(".")
    except ValueError:
        return False
    return hostname == "openrouter.ai"
