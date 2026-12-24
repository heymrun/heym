"""Speech synthesis used by the converter node (text -> audio).

One Supertonic model speaks 31 languages with ten voices. The model and the packages
that run it (``supertonic``, ``soundfile``) ship with every way of running Heym, so
nothing here is configurable. Synthesis runs in a child process, see
``text_to_speech_worker``.

The model is a third-party component with its own license and use restrictions, see
``THIRD-PARTY-NOTICES.md``.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

from app.services import spoken_text

AUTO_LANGUAGE = "auto"
LANGUAGES: frozenset[str] = frozenset(
    "ar bg cs da de el en es et fi fr hi hr hu id it ja ko lt lv nl pl pt ro ru sk sl sv tr uk vi".split()
)

DEFAULT_VOICE = "F1"
VOICES: tuple[str, ...] = ("F1", "F2", "F3", "F4", "F5", "M1", "M2", "M3", "M4", "M5")

DEFAULT_FORMAT = "mp3"
MIME_TYPES: dict[str, str] = {"mp3": "audio/mpeg", "wav": "audio/wav"}

TIMEOUT_SECONDS = 900
# About ten minutes of speech.
MAX_TEXT_CHARS = 10_000
MAX_THREADS = 4

# Images bake the model in, run.sh downloads it; docker/install-tts-model.sh names it.
MODEL_DIRS: tuple[Path, ...] = (
    Path("/opt/heym/tts"),
    Path(__file__).resolve().parents[2] / ".cache" / "tts",
)
# The installer writes the license last, so a directory that has it is complete.
_MODEL_MARKER = "LICENSE"

_WORKER_PATH = Path(__file__).with_name("text_to_speech_worker.py")
_RESULT_NAME = "result.json"
_STREAM = "-"
_STREAM_BYTES = 16 * 1024
_STDERR_TAIL_CHARS = 600

# A user's voice setting holds an ElevenLabs voice id, or one of ours behind this prefix.
VOICE_ID_PREFIX = "heym:"


@dataclass
class TtsResult:
    """One synthesized audio file. ``language`` is empty when the text did not tell it."""

    content: bytes
    mime_type: str
    audio_format: str
    language: str
    voice: str
    duration_seconds: float


def parse_language(raw: object) -> str:
    """Validate a language choice: ``auto`` or one of the codes the model speaks."""
    text = str(raw).strip().lower() if raw not in (None, "") else AUTO_LANGUAGE
    if not text or text == AUTO_LANGUAGE:
        return AUTO_LANGUAGE
    if text not in LANGUAGES:
        raise ValueError(
            f"Text to speech: unsupported language '{text}'. "
            f"Use auto or one of: {', '.join(sorted(LANGUAGES))}."
        )
    return text


def parse_voice(raw: object) -> str:
    """Validate a voice choice, falling back to the default when it is empty."""
    text = str(raw).strip().upper() if raw not in (None, "") else ""
    if not text:
        return DEFAULT_VOICE
    if text not in VOICES:
        raise ValueError(
            f"Text to speech: unknown voice '{text}'. Use one of: {', '.join(VOICES)}."
        )
    return text


def built_in_voice(voice_id: str | None) -> str | None:
    """Return the voice a stored voice setting names, or None for an ElevenLabs voice."""
    if not voice_id or not voice_id.startswith(VOICE_ID_PREFIX):
        return None
    return parse_voice(voice_id.removeprefix(VOICE_ID_PREFIX))


def parse_format(raw: object) -> str:
    """Validate an output format, falling back to the default when it is empty."""
    text = str(raw).strip().lower() if raw not in (None, "") else ""
    if not text:
        return DEFAULT_FORMAT
    if text not in MIME_TYPES:
        raise ValueError(f"Text to speech: unsupported format '{text}'. Use mp3 or wav.")
    return text


def resolve_model() -> Path:
    """Return the directory of the speech model this install ships."""
    for directory in MODEL_DIRS:
        if (directory / _MODEL_MARKER).is_file():
            return directory
    raise ValueError(
        "Text to speech: the speech model was not found. It ships with Heym, so a missing "
        "model means the backend is running outside a standard install. Start Heym with "
        "run.sh or a release image to restore it."
    )


def prepare(text: str, language: str = AUTO_LANGUAGE) -> tuple[str, str]:
    """Return the words to speak and their language, "" when the text does not tell it."""
    spoken = spoken_text.plain_text(text)
    if not spoken:
        raise ValueError("Text to speech: the text is empty")
    if len(spoken) > MAX_TEXT_CHARS:
        raise ValueError(
            f"Text to speech: the text has {len(spoken)} characters, the limit is "
            f"{MAX_TEXT_CHARS}. Split it into shorter parts."
        )
    if language == AUTO_LANGUAGE:
        language = spoken_text.detect_language(spoken, LANGUAGES)
    return (spoken_text.spell_out(spoken, language) if language else spoken), language


def _worker_command(directory: Path, spoken: str, language: str, voice: str, audio: str) -> list:
    """Write the worker's input into ``directory`` and return its command line."""
    text_path = directory / "input.txt"
    text_path.write_text(spoken, encoding="utf-8")
    threads = max(1, min(MAX_THREADS, os.cpu_count() or 1))
    return [
        sys.executable,
        "-P",
        str(_WORKER_PATH),
        str(text_path),
        str(resolve_model()),
        language,
        voice,
        str(threads),
        audio,
        str(directory / _RESULT_NAME),
    ]


def _run_worker(cmd: list[str], result_path: Path) -> dict:
    """Run the synthesis child process and return the payload it wrote."""
    try:
        completed = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(
            f"Text to speech: synthesis timed out after {TIMEOUT_SECONDS}s. "
            "Split the text into shorter parts."
        ) from exc
    except OSError as exc:
        raise ValueError(f"Text to speech: failed to start synthesis: {exc}") from exc

    try:
        payload = json.loads(result_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = None
    if not isinstance(payload, dict):
        stderr = (completed.stderr or b"").decode("utf-8", errors="replace").strip()
        detail = stderr[-_STDERR_TAIL_CHARS:] or f"exit code {completed.returncode}"
        raise ValueError(f"Text to speech: synthesis failed: {detail}")
    if payload.get("error"):
        raise ValueError(f"Text to speech: {payload['error']}")
    return payload


def text_to_audio(
    text: str,
    *,
    language: str = AUTO_LANGUAGE,
    voice: str = DEFAULT_VOICE,
    audio_format: str = DEFAULT_FORMAT,
) -> TtsResult:
    """Speak one text and return the audio file."""
    spoken, language = prepare(text, language)
    with tempfile.TemporaryDirectory(prefix="heym-tts-") as tmp:
        audio_path = Path(tmp) / f"speech.{audio_format}"
        cmd = _worker_command(Path(tmp), spoken, language, voice, str(audio_path))
        payload = _run_worker(cmd, Path(tmp) / _RESULT_NAME)
        content = audio_path.read_bytes()

    return TtsResult(
        content=content,
        mime_type=MIME_TYPES[audio_format],
        audio_format=audio_format,
        language=language,
        voice=voice,
        duration_seconds=float(payload.get("duration_seconds", 0)),
    )


async def stream_speech(spoken: str, language: str, voice: str) -> AsyncIterator[bytes]:
    """Yield mp3 bytes of prepared text while the model still speaks the rest of it."""
    with tempfile.TemporaryDirectory(prefix="heym-tts-") as tmp:
        cmd = _worker_command(Path(tmp), spoken, language, voice, _STREAM)
        process = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        try:
            async with asyncio.timeout(TIMEOUT_SECONDS):
                while data := await process.stdout.read(_STREAM_BYTES):
                    yield data
        finally:
            # The listener may stop or leave before the text ends.
            if process.returncode is None:
                process.kill()
            await process.wait()
