"""The question a browser run asks its user, and the answer of the user who started it.

It asks before it sends a form, and for what only the user can enter, such as a password.

The run waits in one worker process and the answer may reach another one. Both see the files beside
the newest pictures (``frames``), so a question is a file and its answer is a second one that only one
writer can create: the user's first click, Stop, or the run when the time is up. What the user typed
is encrypted in that file, which is gone as soon as the run has read it.

With auto-approve on, a form or a button goes ahead without the question. ``AutoApprove`` is that
switch: one file per run, which the run reads before every press, so turning it off counts at once.
What only the user can enter is always asked.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import uuid
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.services.chat_browser.frames import browser_root
from app.services.encryption import decrypt_text, encrypt_text

WAIT_SECONDS = 600.0
POLL_SECONDS = 0.5
MAX_NOTE_CHARS = 2_000

APPROVED = "approved"
CHANGED = "changed"
DECLINED = "declined"
FILLED = "filled"
EXPIRED = "expired"
STOPPED = "stopped"


class NoOpenQuestionError(LookupError):
    """The question was answered, ran out of time, or its browser is gone."""


class NoBrowserError(LookupError):
    """The browser whose switch was moved is gone."""


class NotTheirsError(PermissionError):
    """Someone other than the user who started the run answered."""


class WrongAnswerError(ValueError):
    """The answer is for another kind of question, or does not fill in every field."""


@dataclass(frozen=True)
class FormField:
    """One thing a form holds, as the page labels it."""

    name: str
    value: str


@dataclass(frozen=True)
class SendRequest:
    """A filled-in form that waits for approval.

    With ``tool`` it is a tool of the website itself: ``button`` is its name, and ``fields`` is what is
    passed to it.
    """

    url: str
    button: str
    fields: tuple[FormField, ...] = ()
    tool: bool = False


@dataclass(frozen=True)
class AskedField:
    """A field only the user can fill in; ``secret`` says what kind of secret it takes, or ""."""

    name: str
    secret: str = ""


@dataclass(frozen=True)
class InputRequest:
    """What only the user can do: fill in ``inputs``, or without any something outside the page."""

    url: str
    message: str
    inputs: tuple[AskedField, ...] = ()
    # Pressed once the fields are filled in; ``fields`` is what the form holds already.
    button: str = ""
    fields: tuple[FormField, ...] = ()


@dataclass(frozen=True)
class Decision:
    """What the user decided; ``note`` is the change they asked for, ``values`` what they typed.

    ``auto`` marks an approval nobody clicked, because auto-approve was on.
    """

    kind: str
    note: str = ""
    values: tuple[str, ...] = field(default=(), repr=False)
    auto: bool = False


@dataclass(frozen=True)
class OpenQuestion:
    """What a run waits with for the user who started it. Of an ``InputRequest`` it knows only the
    page and the message: what the page holds and asks for is shown in the chat."""

    question_id: uuid.UUID
    conversation_id: uuid.UUID
    run_id: uuid.UUID
    request: SendRequest | InputRequest
    asked_at: datetime
    expires_at: datetime


def _question_path(conversation_id: uuid.UUID, run_id: uuid.UUID) -> Path:
    return browser_root() / "questions" / conversation_id.hex / f"{run_id.hex}.json"


def _switch_path(conversation_id: uuid.UUID, run_id: uuid.UUID) -> Path:
    return browser_root() / "switches" / conversation_id.hex / f"{run_id.hex}.json"


def _answer_path(question: Path, question_id: uuid.UUID) -> Path:
    return question.with_name(f"{question.stem}-{question_id.hex}.json")


def _create(path: Path, content: dict[str, Any]) -> bool:
    """Write a file nobody wrote yet; False when somebody did."""
    try:
        handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    with open(handle, "w", encoding="utf-8") as out:
        json.dump(content, out)
    return True


def _read(path: Path) -> dict[str, Any] | None:
    try:
        content = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return content if isinstance(content, dict) else None


def _sealed(decision: Decision) -> dict[str, Any]:
    content = {"kind": decision.kind, "note": decision.note, "auto": decision.auto}
    if decision.values:
        content["values"] = encrypt_text(json.dumps(decision.values))
    return content


def _unsealed(answer: dict[str, Any]) -> Decision:
    values = json.loads(decrypt_text(answer["values"])) if answer.get("values") else ()
    return Decision(
        str(answer.get("kind") or EXPIRED),
        str(answer.get("note") or ""),
        tuple(map(str, values)),
        auto=answer.get("auto") is True,
    )


class AutoApprove:
    """The switch of one run. Off until the user moves it or their message allows it, and off again
    once the run closed it."""

    def __init__(self, conversation_id: uuid.UUID, run_id: uuid.UUID, user_id: uuid.UUID) -> None:
        self._user_id = user_id
        self._path = _switch_path(conversation_id, run_id)
        self._allowed = False

    def open(self) -> None:
        """Let the user move the switch from now on."""
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _create(self._path, {"user_id": str(self._user_id)})

    def allow(self) -> None:
        """The user's message allows it. Where they put the switch themselves still counts more."""
        self._allowed = True

    def on(self) -> bool:
        switch = _read(self._path)
        return switch is not None and switch.get("on", self._allowed) is True

    def close(self) -> None:
        """Remove the switch, and the folder when nothing else is in it."""
        self._path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):
            self._path.parent.rmdir()


def set_auto_approve(
    conversation_id: uuid.UUID, run_id: uuid.UUID, user_id: uuid.UUID, on: bool
) -> None:
    """Move the switch of a running browser; only the user who started the run may."""
    path = _switch_path(conversation_id, run_id)
    switch = _read(path)
    if switch is None:
        raise NoBrowserError
    if switch.get("user_id") != str(user_id):
        raise NotTheirsError
    # Replaced whole: the run may read it at the same moment.
    part = path.with_name(f"{path.stem}-{uuid.uuid4().hex}.part")
    try:
        _create(part, {**switch, "on": on})
        os.replace(part, path)
    except FileNotFoundError as exc:
        raise NoBrowserError from exc


class Question:
    """One open question of a run; ``inputs`` is how many fields the user fills in, if it asks that."""

    def __init__(
        self,
        conversation_id: uuid.UUID,
        run_id: uuid.UUID,
        user_id: uuid.UUID,
        inputs: int | None = None,
    ) -> None:
        self.id = uuid.uuid4()
        self._user_id = user_id
        self._inputs = inputs
        self._path = _question_path(conversation_id, run_id)
        self._answer = _answer_path(self._path, self.id)

    def open(self, request: SendRequest | InputRequest, seconds: float) -> None:
        """Let the user answer for the next ``seconds``.

        The file holds what is asked as well, so the user's list of open requests can show it while
        the chat is not on their screen.
        """
        self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._path.unlink(missing_ok=True)
        now = datetime.now(timezone.utc)
        _create(
            self._path,
            {
                "question_id": str(self.id),
                "user_id": str(self._user_id),
                "inputs": self._inputs,
                # A form to send can be approved from the list. What the user has to enter, such as
                # a password, is asked in the chat, which has the fields for it: the list leads there.
                "request": {"url": request.url, "message": request.message}
                if isinstance(request, InputRequest)
                else asdict(request),
                "asked_at": now.isoformat(),
                "expires_at": (now + timedelta(seconds=seconds)).isoformat(),
            },
        )

    async def wait(
        self, seconds: float, *, approves: Callable[[], bool] = lambda: False
    ) -> Decision:
        """The user's answer, or ``EXPIRED`` when there is none after ``seconds``.

        ``approves`` is asked meanwhile: turning auto-approve on answers the open question too.
        """
        loop = asyncio.get_running_loop()
        ends = loop.time() + seconds
        while True:
            answer = _read(self._answer)
            if answer is None and approves():
                _create(self._answer, _sealed(Decision(APPROVED, auto=True)))
                # Theirs, when a click came first.
                answer = _read(self._answer)
            if answer is None and loop.time() >= ends:
                # Taking the answer's place ourselves tells a late click that it came too late.
                if _create(self._answer, {"kind": EXPIRED}):
                    return Decision(EXPIRED)
                answer = _read(self._answer)
            if answer is not None:
                return _unsealed(answer)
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
    # A note goes to the model, so it is no answer where the user was asked for a secret.
    kinds = (APPROVED, CHANGED) if asked.get("inputs") is None else (FILLED,)
    if decision.kind not in (*kinds, DECLINED):
        raise WrongAnswerError
    if len(decision.values) != (asked["inputs"] if decision.kind == FILLED else 0):
        raise WrongAnswerError
    try:
        first = _create(_answer_path(path, question_id), _sealed(decision))
    except FileNotFoundError as exc:
        raise NoOpenQuestionError from exc
    if not first:
        raise NoOpenQuestionError


def _open_question(path: Path, user_id: uuid.UUID, now: datetime) -> OpenQuestion | None:
    """The question in ``path`` while this user can still answer it."""
    asked = _read(path)
    if asked is None or asked.get("user_id") != str(user_id):
        return None
    try:
        stored = dict(asked["request"])
        request: SendRequest | InputRequest
        if asked.get("inputs") is None:
            request = SendRequest(
                url=str(stored["url"]),
                button=str(stored["button"]),
                fields=tuple(FormField(**field) for field in stored["fields"]),
                tool=stored.get("tool") is True,
            )
        else:
            request = InputRequest(url=str(stored["url"]), message=str(stored["message"]))
        question = OpenQuestion(
            question_id=uuid.UUID(str(asked["question_id"])),
            conversation_id=uuid.UUID(path.parent.name),
            run_id=uuid.UUID(path.stem),
            request=request,
            asked_at=datetime.fromisoformat(str(asked["asked_at"])),
            expires_at=datetime.fromisoformat(str(asked["expires_at"])),
        )
    except (KeyError, TypeError, ValueError):
        return None
    # A question can outlive its run when the process ended before it could close it.
    if question.expires_at <= now or _answer_path(path, question.question_id).exists():
        return None
    return question


def open_questions(user_id: uuid.UUID) -> list[OpenQuestion]:
    """What this user's browsers wait with, the one that ends first first."""
    now = datetime.now(timezone.utc)
    # An answer's name carries a dash, a question's is the run's id alone.
    files = [
        path for path in (browser_root() / "questions").glob("*/*.json") if "-" not in path.stem
    ]
    found = [question for path in files if (question := _open_question(path, user_id, now))]
    return sorted(found, key=lambda question: question.expires_at)


def stop_questions(conversation_id: str) -> None:
    """End the wait of a stopped conversation's browser, whichever worker it waits in."""
    folder = browser_root() / "questions" / conversation_id.replace("-", "")
    for path in folder.glob("*.json"):
        question_id = (_read(path) or {}).get("question_id")
        if question_id:
            # Gone already: the run ended by itself.
            with contextlib.suppress(FileNotFoundError):
                _create(_answer_path(path, uuid.UUID(str(question_id))), {"kind": STOPPED})
