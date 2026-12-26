"""Where a Google credential sends its model requests.

Without a project the credential calls Google AI Studio's OpenAI-compatible endpoint. With a Google
Cloud project it calls Gemini on Agent Platform (Vertex AI), which bills that project. Only this
module turns a credential config into a base URL: the host is always built here, never entered.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

GOOGLE_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
GOOGLE_IMAGEN_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

GOOGLE_DEFAULT_LOCATION = "global"
# Every Gemini text model on Agent Platform documents this window.
AGENT_PLATFORM_CONTEXT_WINDOW = 1_048_576

_MULTI_REGIONS = frozenset({"eu", "us"})
_PROJECT_ID = re.compile(r"[a-z][a-z0-9-]{4,28}[a-z0-9]")
_REGION = re.compile(r"[a-z]{2,20}-[a-z]{2,20}[0-9]{1,2}")
_MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,127}")
_BASE_URL = re.compile(
    r"https://[a-z0-9.-]+/v1/projects/([a-z0-9-]+)/locations/([a-z0-9-]+)/publishers/google"
)

PROJECT_ID_MESSAGE = (
    "Google project_id must be a Google Cloud project ID: 6 to 30 lowercase letters, digits or "
    "hyphens, starting with a letter"
)
LOCATION_MESSAGE = "Google location must be global, eu, us or a region such as europe-west4"


@dataclass(frozen=True)
class AgentPlatformModel:
    """A Gemini model on Agent Platform and the kinds of location that serve it."""

    id: str
    name: str
    locations: frozenset[str]
    # The thinking levels Google accepts for it, lowest first. It answers 400 to any other.
    levels: tuple[str, ...] = ()

    @property
    def reasoning_efforts(self) -> list[str]:
        """The levels Heym also offers as a reasoning effort."""
        return [level for level in self.levels if level != "minimal"]


_REGIONAL = "region"
_LEVELS = ("minimal", "low", "medium", "high", "xhigh")
_EFFORT_RANKS = {"none": 0, "max": len(_LEVELS) - 1} | {
    level: rank for rank, level in enumerate(_LEVELS)
}


def _model(
    model_id: str, name: str, *locations: str, levels: tuple[str, ...] = ()
) -> AgentPlatformModel:
    return AgentPlatformModel(model_id, name, frozenset(locations), levels)


# Listing publisher models is documented for OAuth only, so the list is kept here, from
# https://docs.cloud.google.com/gemini/platform/resources/locations (2026-12-26). The first model a
# location serves is its default. Any other model ID can be typed. The levels were checked against
# the live API on the same day.
AGENT_PLATFORM_MODELS: tuple[AgentPlatformModel, ...] = (
    _model("gemini-helium", "Gemini Helium", "global", "us", levels=_LEVELS),
    _model("gemini-4-hydrogen", "Gemini Hydrogen", "global", "us", "eu", levels=_LEVELS[1:]),
    _model("gemini-4-neon", "Gemini Neon", "global", "us", "eu", levels=_LEVELS[1:]),
    _model("gemini-4-carbon", "Gemini Carbon", "global", "us", "eu", levels=_LEVELS[1:4]),
    _model("gemini-4-argon", "Gemini Argon", "global", "us", "eu", levels=_LEVELS[1:4]),
    _model("gemini-nano-banana-3", "Gemini Nano Banana 3 (image)", "global"),
    _model("gemini-3.1-flash-image", "Gemini 3.1 Flash Image", "global", "us", "eu"),
    _model("gemini-3.8-flash", "Gemini 3.8 Flash", "global", "us", "eu", levels=_LEVELS[1:4]),
    _model(
        "gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite", "global", "us", "eu", levels=_LEVELS[:4]
    ),
    _model("gemini-2.5-flash", "Gemini 2.5 Flash", _REGIONAL),
    _model("gemini-2.5-pro", "Gemini 2.5 Pro", _REGIONAL),
    _model("gemini-2.5-flash-lite", "Gemini 2.5 Flash-Lite", _REGIONAL),
)


def _text(value: Any) -> str:
    return str(value or "").strip()


def google_project_id(config: Mapping[str, Any]) -> str:
    """The Google Cloud project a credential bills, or "" for Google AI Studio."""
    return _text(config.get("project_id"))


def google_location(config: Mapping[str, Any]) -> str:
    """The Agent Platform location of a credential."""
    return _text(config.get("location")) or GOOGLE_DEFAULT_LOCATION


def agent_platform_base_url(project_id: str, location: str) -> str:
    """The Gemini publisher path of one project and location. Raises ValueError when malformed."""
    if not _PROJECT_ID.fullmatch(project_id):
        raise ValueError(PROJECT_ID_MESSAGE)
    if location == GOOGLE_DEFAULT_LOCATION:
        host = "aiplatform.googleapis.com"
    elif location in _MULTI_REGIONS:
        host = f"aiplatform.{location}.rep.googleapis.com"
    elif _REGION.fullmatch(location):
        host = f"{location}-aiplatform.googleapis.com"
    else:
        raise ValueError(LOCATION_MESSAGE)
    return f"https://{host}/v1/projects/{project_id}/locations/{location}/publishers/google"


def google_base_url(config: Mapping[str, Any]) -> str:
    """The base URL of a Google credential config. Raises ValueError when a field is malformed."""
    project_id = google_project_id(config)
    if not project_id:
        return GOOGLE_OPENAI_BASE_URL
    return agent_platform_base_url(project_id, google_location(config))


def llm_base_url(
    credential_type: Any, config: Mapping[str, Any], *, official_openai: bool = False
) -> str | None:
    """The base URL a model request on this credential uses; None for the provider's default.

    `official_openai` is for callers that never read a base URL from an OpenAI credential.
    """
    kind = getattr(credential_type, "value", credential_type)
    if kind == "google":
        return google_base_url(config)
    if kind == "openai" and official_openai:
        return None
    return _text(config.get("base_url")) or None


def is_agent_platform_base_url(base_url: Any) -> bool:
    """True only for a URL `agent_platform_base_url` builds, so no lookalike host passes."""
    url = str(base_url or "").rstrip("/")
    match = _BASE_URL.fullmatch(url)
    if match is None:
        return False
    try:
        return agent_platform_base_url(match.group(1), match.group(2)) == url
    except ValueError:
        return False


def _bare_model_id(model: str) -> str:
    model_id = _text(model)
    for prefix in ("publishers/google/", "google/", "models/"):
        model_id = model_id.removeprefix(prefix)
    return model_id


def agent_platform_model_url(base_url: Any, model: str) -> str:
    """The generateContent URL of a model. The ID is user input, so it may not add a path."""
    model_id = _bare_model_id(model)
    if not _MODEL_ID.fullmatch(model_id):
        raise ValueError(f"{model!r} is not a Gemini model ID")
    return f"{str(base_url).rstrip('/')}/models/{model_id}:generateContent"


def agent_platform_models(location: str) -> list[AgentPlatformModel]:
    """The models to offer for a location, its default first."""
    kind = location if location in {GOOGLE_DEFAULT_LOCATION, *_MULTI_REGIONS} else _REGIONAL
    return [model for model in AGENT_PLATFORM_MODELS if kind in model.locations]


def agent_platform_thinking_level(model: str, effort: str | None) -> str | None:
    """The closest thinking level a model accepts for a Heym reasoning effort.

    None leaves the model at Google's default: without an effort, and for a model whose levels are
    not known here, where a guess could be answered with 400.
    """
    rank = _EFFORT_RANKS.get(_text(effort).lower())
    model_id = _bare_model_id(model)
    levels = next((m.levels for m in AGENT_PLATFORM_MODELS if m.id == model_id), ())
    if rank is None or not levels:
        return None
    reachable = [level for level in levels if _EFFORT_RANKS[level] <= rank]
    return (reachable[-1] if reachable else levels[0]).upper()
