"""The question a browser run asks before it sends a form, and the answer of the user who started it.

The run waits in one worker process and the answer may reach another one. Both see the files beside
the newest pictures (``frames``), so a question is a file and its answer is a second one that only one
writer can create: the user's first click, Stop, or the run when the time is up.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.services.chat_browser.frames import browser_root

WAIT_SECONDS = 600.0
POLL_SECONDS = 0.5
MAX_NOTE_CHARS = 2_000

APPROVED = "approved"
CHANGED = "changed"
DECLINED = "declined"
EXPIRED = "expired"
STOPPED = "stopped"


class NoOpenQuestionError(LookupError):
    """The question was answered, ran out of time, or its browser is gone."""


class NotTheirsError(PermissionError):
    """Someone other than the user who started the run answered."""


@dataclass(frozen=True)
class FormField:
    """One thing a form holds, as the page labels it."""

    name: str
    value: str


@dataclass(frozen=True)
class SendRequest:
    """A filled-in form that waits for approval."""

    url: str
    button: str
    fields: tuple[FormField, ...] = ()


@dataclass(frozen=True)
class Decision:
    """What the user decided; ``note`` is the change they asked for."""

    kind: str
    note: str = ""


def _question_path(conversation_id: uuid.UUID, run_id: uuid.UUID) -> Path:
    return browser_root() / "questions" / conversation_id.hex / f"{run_id.hex}.json"


def _answer_path(question: Path, question_id: uuid.UUID) -> Path:
    return question.with_name(f"{question.stem}-{question_id.hex}.json")


def _create(path: Path, content: dict[str, str]) -> bool:
    """Write a file nobody wrote yet; False when somebody did."""
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with open(handle, "w", encoding="utf-8") as out:
        json.dump(content, out)
    return True


def _read(path: Path) -> dict[str, str] | None:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return content if isinstance(content, dict) else None


class Question:
    """One open question of a run."""

    def __init__(self, conversation_id: uuid.UUID, run_id: uuid.UUID, user_id: uuid.UUID) -> None:
        self.id = uuid.uuid4()
        self._user_id = user_id
        self._path = _question_path(conversation_id, run_id)
        self._answer = _answer_path(self._path, self.id)

    def open(self) -> None:
        """Let the user answer from now on."""
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._path.unlink(missing_ok=True)
        _create(self._path, {"question_id": str(self.id), "user_id": str(self._user_id)})

    async def wait(self, seconds: float) -> Decision:
        """The user's answer, or ``EXPIRED`` when there is none after ``seconds``."""
        loop = asyncio.get_running_loop()
        ends = loop.time() + seconds
        while True:
            answer = _read(self._answer)
            if answer is None and loop.time() >= ends:
                # Taking the answer's place ourselves tells a late click that it came too late.
                if _create(self._answer, {"kind": EXPIRED}):
                    return Decision(EXPIRED)
                answer = _read(self._answer)
            if answer is not None:
                return Decision(str(answer.get("kind") or EXPIRED), str(answer.get("note") or ""))
            await asyncio.sleep(POLL_SECONDS)

    def close(self) -> None:
        """Remove the question and its answer, and the folder when nothing else is in it."""
        for path in (self._path, self._answer):
            path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            self._path.parent.rmdir()


def answer_question(
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    question_id: uuid.UUID,
    user_id: uuid.UUID,
    decision: Decision,
) -> None:
    """Give the waiting run its answer; the first one counts."""
    path = _question_path(conversation_id, run_id)
    asked = _read(path)
    if asked is None or asked.get("question_id") != str(question_id):
        raise NoOpenQuestionError
    if asked.get("user_id") != str(user_id):
        raise NotTheirsError
    try:
        first = _create(
            _answer_path(path, question_id), {"kind": decision.kind, "note": decision.note}
        )
    except FileNotFoundError as exc:
        raise NoOpenQuestionError from exc
    if not first:
        raise NoOpenQuestionError


def stop_questions(conversation_id: str) -> None:
    """End the wait of a stopped conversation's browser, whichever worker it waits in."""
    folder = browser_root() / "questions" / conversation_id.replace("-", "")
    for path in folder.glob("*.json"):
        question_id = (_read(path) or {}).get("question_id")
        if question_id:
            # Gone already: the run ended by itself.
            with contextlib.suppress(FileNotFoundError):
                _create(_answer_path(path, uuid.UUID(question_id)), {"kind": STOPPED})
