"""Child process that speaks one text into an audio file.

``text_to_speech_service`` runs this file as a script. A separate process keeps
native, CPU-bound synthesis off the backend's interpreter lock and lets the
parent enforce the timeout by killing it.

Usage: ``text_to_speech_worker.py TEXT MODEL_DIR LANGUAGE VOICE THREADS AUDIO RESULT``.
``LANGUAGE`` may be empty. ``AUDIO`` receives the speech, its suffix names the format; ``-``
streams mp3 to stdout while the model still speaks. ``RESULT`` receives JSON:
``{"duration_seconds"}`` or ``{"error"}``.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    import numpy

STREAM = "-"
# The model's own code for text whose language it is not told.
_UNKNOWN_LANGUAGE = "na"
_PAUSE_SECONDS = 0.3
# Written into the file's tags, so the audio says that a machine made it.
AUDIO_COMMENT = "AI-generated speech"

# The model fails on audio of more than about 70 seconds in one piece. Korean, Japanese
# and Chinese characters take several times longer to say than Latin letters.
_CHUNK_CHARS = 280
_DENSE_CHUNK_CHARS = 100
_MIN_CHUNK_CHARS = 20
# A listener waits for the first chunk, so a stream starts with a short one.
_FIRST_STREAMED_CHARS = 100
# 96 kbit/s throughout: a stream has no header with its length, and players work the
# length out from the bitrate of the first frames.
_STREAM_BITRATE = {"bitrate_mode": "CONSTANT", "compression_level": 0.8}
_DENSE_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")

# Where to split, best place first: lines, sentences, clauses, words.
_BREAKS = (
    re.compile(r"\n+"),
    re.compile(r"(?<=[.!?…])\s+|(?<=[。！？])"),
    re.compile(r"(?<=[,;:])\s+|(?<=[、，；：])"),
    re.compile(r"\s+"),
)

# Currency signs the model has no sound for; dropping them would change what is said.
_SPOKEN_SYMBOLS = {"₺": "lira", "₹": "rupee", "₽": "rubl", "₴": "hryvnia"}


class WorkerError(Exception):
    """A failure the user can act on; its message is returned as-is."""


def split_text(text: str, limit: int, level: int = 0) -> list[str]:
    """Split text into chunks of at most ``limit`` characters at the best break available."""
    text = text.strip()
    if not text:
        return []
    if level > 0 and len(text) <= limit:
        return [text]
    if level == len(_BREAKS):
        return [text[start : start + limit] for start in range(0, len(text), limit)]

    chunks: list[str] = []
    for part in _BREAKS[level].split(text):
        for piece in split_text(part, limit, level + 1):
            # Lines stay apart: the pause between them is the one a reader makes.
            if level > 0 and chunks and len(chunks[-1]) + len(piece) + 1 <= limit:
                chunks[-1] = f"{chunks[-1]} {piece}"
            else:
                chunks.append(piece)
    return chunks


class StdoutFile:
    """A write-only file over stdout for an encoder that wants to seek.

    The encoder goes back once, at the end, to fill in the length in the header. Those
    bytes have already left, so writes before the end are dropped.
    """

    def __init__(self) -> None:
        self._position = 0
        self._end = 0

    def write(self, data: bytes) -> int:
        """Send new bytes on at once; count and drop the ones that rewrite old ones."""
        size = len(data)
        if self._position == self._end:
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
            self._end += size
        self._position += size
        return size

    def seek(self, offset: int, whence: int = 0) -> int:
        """Move within the bytes written so far."""
        base = {0: 0, 1: self._position, 2: self._end}[whence]
        self._position = base + offset
        return self._position

    def tell(self) -> int:
        """Return the position the encoder believes to be at."""
        return self._position


def chunk_limit(text: str) -> int:
    """Return how many characters of ``text`` the model takes at once."""
    return _DENSE_CHUNK_CHARS if _DENSE_RE.search(text) else _CHUNK_CHARS


def speakable(text: str, unsupported: Callable[[str], list[str]]) -> str:
    """Spell out or drop the characters the model cannot say."""
    for symbol, spoken in _SPOKEN_SYMBOLS.items():
        text = text.replace(symbol, f" {spoken} ")
    for char in unsupported(text):
        text = text.replace(char, " ")
    return " ".join(text.split())


def speak(say: Callable[[str], numpy.ndarray], text: str) -> list[numpy.ndarray]:
    """Speak one chunk, in halves when the model finds it too long."""
    try:
        return [say(text)]
    except Exception:
        # Digits and abbreviations can take far longer to say than their length suggests.
        if len(text) <= _MIN_CHUNK_CHARS:
            raise
        parts = split_text(text, max(_MIN_CHUNK_CHARS, len(text) // 2), 1)
        return [samples for part in parts for samples in speak(say, part)]


def synthesize(
    text: str, model_dir: str, language: str, voice: str, threads: int, audio_path: str
) -> float:
    """Write the spoken text to ``audio_path`` and return its length in seconds."""
    import numpy
    import soundfile
    from supertonic import TTS

    engine = TTS(
        model_dir=model_dir,
        auto_download=False,
        intra_op_num_threads=threads,
        inter_op_num_threads=1,
    )
    style = engine.get_voice_style(voice)
    processor = engine.model.text_processor

    def say(chunk: str) -> numpy.ndarray:
        samples, _ = engine.synthesize(chunk, voice_style=style, lang=language or _UNKNOWN_LANGUAGE)
        return samples.squeeze()

    lines = [speakable(line, lambda t: processor.validate_text(t)[1]) for line in text.split("\n")]
    # A line of punctuation or symbols has nothing to say.
    spoken = "\n".join(line for line in lines if any(char.isalnum() for char in line))
    chunks = split_text(spoken, chunk_limit(spoken))
    if not chunks:
        raise WorkerError("the text has no words to say")

    streams = audio_path == STREAM
    if streams:
        chunks[:1] = split_text(chunks[0], _FIRST_STREAMED_CHARS, 1)

    pause = numpy.zeros(int(_PAUSE_SECONDS * engine.sample_rate), dtype=numpy.float32)
    with soundfile.SoundFile(
        StdoutFile() if streams else audio_path,
        "w",
        samplerate=engine.sample_rate,
        channels=1,
        format="MP3" if streams else Path(audio_path).suffix[1:].upper(),
        **(_STREAM_BITRATE if streams else {}),
    ) as handle:
        handle.comment = AUDIO_COMMENT
        frames = 0
        for chunk in chunks:
            for samples in speak(say, chunk):
                if frames:
                    handle.write(pause)
                    frames += pause.size
                handle.write(samples)
                frames += samples.size
    return round(frames / engine.sample_rate, 2)


def main(argv: list[str]) -> int:
    """Speak one text; the exit code says whether AUDIO holds it."""
    if len(argv) != 7:
        print(__doc__, file=sys.stderr)
        return 2
    text_path, model_dir, language, voice, threads, audio_path, result_path = argv

    try:
        text = Path(text_path).read_text(encoding="utf-8")
        duration = synthesize(text, model_dir, language, voice, int(threads), audio_path)
        payload: dict[str, object] = {"duration_seconds": duration}
        code = 0
    except WorkerError as exc:
        payload = {"error": str(exc)}
        code = 1

    Path(result_path).write_text(json.dumps(payload), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
