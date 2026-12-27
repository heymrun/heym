"""The newest picture of each running browser, and the limit on how many run at once.

Pictures stay out of the chat stream, whose events are stored and replayed. They are files beside
the chat workspaces, which every worker process of the main instance shares: one file per run,
replaced with each frame and deleted with the run.
"""

from __future__ import annotations

import contextlib
import logging
import os
import shutil
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app.services.file_sandbox import workspace

try:
    import fcntl
except ImportError:  # Windows development: one process, no shared limit
    fcntl = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

MAX_SESSIONS_ENV = "HEYM_CHAT_BROWSER_MAX_SESSIONS"
_DEFAULT_MAX_SESSIONS = 4
# Longer than any run; what is older was left behind by a process that ended.
_STALE_SECONDS = 60 * 60


def browser_root() -> Path:
    return workspace.sandbox_root() / "browser"


def _frame_path(conversation_id: uuid.UUID, run_id: uuid.UUID) -> Path:
    return browser_root() / "frames" / conversation_id.hex / f"{run_id.hex}.jpg"


def read_frame(conversation_id: uuid.UUID, run_id: uuid.UUID) -> bytes | None:
    """The newest picture of a run, or None when it has none (any more)."""
    try:
        return _frame_path(conversation_id, run_id).read_bytes()
    except OSError:
        return None


class FrameFile:
    """One run's picture on disk."""

    def __init__(self, conversation_id: uuid.UUID, run_id: uuid.UUID) -> None:
        self._path = _frame_path(conversation_id, run_id)

    def write(self, jpeg: bytes) -> None:
        """Replace the picture; a reader sees the old one or the new one, never half of one."""
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        part = self._path.with_suffix(".part")
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as out:
            out.write(jpeg)
        os.replace(part, self._path)

    def delete(self) -> None:
        """Remove the picture, and the conversation's folder when nothing else is in it."""
        for path in (self._path, self._path.with_suffix(".part")):
            path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            self._path.parent.rmdir()


def sweep_stale_frames(now: float | None = None) -> None:
    """Remove pictures, questions and switches of runs whose process ended before it could."""
    cutoff = (now or time.time()) - _STALE_SECONDS
    kept = [browser_root() / name for name in ("frames", "questions", "switches")]
    for folder in [item for root in kept if root.is_dir() for item in root.iterdir()]:
        try:
            if folder.stat().st_mtime < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue


def max_sessions() -> int:
    """How many browsers may run at once on this instance."""
    raw = os.environ.get(MAX_SESSIONS_ENV, "").strip()
    try:
        return max(1, int(raw)) if raw else _DEFAULT_MAX_SESSIONS
    except ValueError:
        logger.warning(
            "%s=%r is not a number; using %d", MAX_SESSIONS_ENV, raw, _DEFAULT_MAX_SESSIONS
        )
        return _DEFAULT_MAX_SESSIONS


@contextmanager
def session_slot() -> Iterator[bool]:
    """Hold one of the instance's browser slots; yields False when all are taken.

    A slot is a locked file, so it is shared by the worker processes and comes back by itself when
    a process dies.
    """
    if fcntl is None:
        yield True
        return
    folder = browser_root() / "slots"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for number in range(max_sessions()):
        handle = os.open(folder / str(number), os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            os.close(handle)
            continue
        try:
            yield True
        finally:
            os.close(handle)
        return
    yield False
