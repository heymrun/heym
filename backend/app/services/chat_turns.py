"""The chat turn a conversation is running, kept so that a restart does not lose it.

A turn runs in one process as an asyncio task, for minutes when it calls tools. When that process
goes away, another one continues the turn (`chat_turn_recovery.py`) instead of asking the model
again from the start. Nothing of the chat is stored twice for it: the question is the
conversation's last user message, the steps the user saw are in `chat_stream_events`, and only
what the model asked its tools and got back, which is nowhere else in full, goes into
`dashboard_chat_turn_steps`. All of it is deleted when the reply is done.

A tool call is written down before it runs. One without a result therefore may have done its work:
the model is told so, and nothing runs twice by itself. Only the process named in `worker_id` may
finish a turn, so one that was only slow and lost its turn meanwhile saves nothing.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import uuid
import zlib
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

import sqlalchemy as sa
from cryptography.fernet import InvalidToken
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DashboardChatTurn, DashboardChatTurnStep
from app.db.session import async_session_maker
from app.services.chat_reply_versions import is_action_tool
from app.services.encryption import get_fernet, get_multi_fernet

WORKER_ID = f"{socket.gethostname()[:200]}:{os.getpid()}:{uuid.uuid4().hex[:8]}"

READ_INTERRUPTED = (
    "Heym restarted while this ran, so there is no result. It only reads: call it again if you "
    "still need it."
)
ACTION_INTERRUPTED = (
    "Heym restarted while this ran, so its result is unknown. It may be done, partly done, still "
    "running in Heym or not started. Look at what is there now before you repeat it (for a "
    "workflow: its active runs and its run history), and repeat it only when it did not happen."
)
NOT_STARTED = "Heym restarted before this call started. Call it again if it is still needed."
GIVEN_UP_NOTE = (
    "\n\nHeym restarted while it wrote this reply and could not continue it. "
    "Please send your message again."
)
# What reading a turn back raises when its content is damaged or its key is gone.
UNREADABLE = (InvalidToken, zlib.error, ValueError, KeyError, TypeError)

HEARTBEAT_SECONDS = 5
# Without a heartbeat for this long, the process counts as gone and another one takes the turn.
STALE_AFTER_SECONDS = 20
# A turn that takes its process down with it must not do so forever.
MAX_RECOVERIES = 3
MAX_TURN_AGE = timedelta(hours=24)

# Files a message names without holding their content.
_SEALED_KINDS = frozenset({"image", "zip"})


class TurnTakenOver(asyncio.CancelledError):
    """Another process runs this turn now, so this one stops without saving or saying anything."""


class TurnSettings(BaseModel):
    """What a turn may do and with which model; the question itself stays in the conversation."""

    credential_id: uuid.UUID
    model: str
    allow_build: bool = False
    skill_only: bool = False
    build_target_workflow_id: uuid.UUID | None = None
    # Set when the turn runs as the message's author and not as the worker's user.
    author_id: uuid.UUID | None = None
    regenerate_of: uuid.UUID | None = None
    interrupted: bool = False
    browser_approval: bool = False
    browser_input: bool = False
    browser_offer: bool = False
    # Images and zips sent with the message, sealed; the message holds the text of other files.
    files: str | None = None

    def with_files(self, attachments: Sequence[dict[str, Any]]) -> TurnSettings:
        kept = [item for item in attachments if item.get("kind") in _SEALED_KINDS]
        return self.model_copy(update={"files": _seal(kept)}) if kept else self

    def open_files(self) -> list[dict[str, Any]]:
        return _open(self.files) if self.files else []


@dataclass
class TurnProgress:
    """What the model asked for and got back so far, after the conversation's own messages."""

    messages: list[dict[str, Any]] = field(default_factory=list)
    # What the build tools remember, for example that the last save passed its test.
    build: dict[str, Any] | None = None

    @property
    def rounds(self) -> int:
        return sum(message.get("role") == "assistant" for message in self.messages)

    def answer_open_calls(self, started: Collection[str]) -> None:
        """Answer the calls a restart cut off: the model cannot go on before each has a result."""
        settled: list[dict[str, Any]] = []
        open_calls: list[dict[str, Any]] = []
        for message in self.messages:
            if message.get("role") == "assistant":
                settled += [_interrupted_answer(call, started) for call in open_calls]
                open_calls = list(message.get("tool_calls") or [])
            else:
                answered = message.get("tool_call_id")
                open_calls = [call for call in open_calls if call.get("id") != answered]
            settled.append(message)
        self.messages = settled + [_interrupted_answer(call, started) for call in open_calls]


def _interrupted_answer(call: dict[str, Any], started: Collection[str]) -> dict[str, Any]:
    if call.get("id") not in started:
        text = NOT_STARTED
    elif is_action_tool(str((call.get("function") or {}).get("name") or "")):
        text = ACTION_INTERRUPTED
    else:
        text = READ_INTERRUPTED
    return {"role": "tool", "content": text, "tool_call_id": call.get("id")}


def _seal(value: Any) -> str:
    """Compressed before it is encrypted, because encrypted text no longer compresses."""
    return get_fernet().encrypt(zlib.compress(json.dumps(value, default=str).encode())).decode()


def _open(sealed: str) -> Any:
    return json.loads(zlib.decompress(get_multi_fernet().decrypt(sealed.encode())))


class TurnJournal:
    """Writes down what the model asks for and gets back. Without a `turn_id` it writes nothing."""

    def __init__(
        self,
        conversation_id: uuid.UUID,
        turn_id: uuid.UUID | None,
        progress: TurnProgress | None = None,
    ) -> None:
        self._conversation_id = conversation_id
        self._turn_id = turn_id
        self.progress = progress or TurnProgress()
        # What the build tools remember, read again for every message.
        self.build_state: Callable[[], dict[str, Any]] | None = None

    async def add(self, message: dict[str, Any]) -> None:
        """Keep one message. Raises when it cannot: no tool may run without a record of it."""
        if self._turn_id is None:
            return
        build = self.build_state() if self.build_state is not None else None
        # A tool result can be long: compress and encrypt it off the event loop.
        sealed = await asyncio.to_thread(_seal, {"message": message, "build": build})
        mine = sa.select(
            DashboardChatTurn.conversation_id, DashboardChatTurn.turn_id, sa.literal(sealed)
        ).where(
            DashboardChatTurn.conversation_id == self._conversation_id,
            DashboardChatTurn.turn_id == self._turn_id,
            DashboardChatTurn.worker_id == WORKER_ID,
        )
        async with async_session_maker() as db:
            added = await db.execute(
                sa.insert(DashboardChatTurnStep).from_select(
                    ["conversation_id", "turn_id", "sealed"], mine
                )
            )
            await db.commit()
            if added.rowcount:
                return
            turn = await db.get(DashboardChatTurn, self._conversation_id)
        # Without a row the turn was stopped in another process, which does not reach this one.
        if runs_elsewhere(turn) and turn.turn_id == self._turn_id:
            raise TurnTakenOver


async def read_progress(
    db: AsyncSession, conversation_id: uuid.UUID, turn_id: uuid.UUID
) -> TurnProgress:
    rows = await db.scalars(
        sa.select(DashboardChatTurnStep.sealed)
        .where(
            DashboardChatTurnStep.conversation_id == conversation_id,
            DashboardChatTurnStep.turn_id == turn_id,
        )
        .order_by(DashboardChatTurnStep.id)
    )
    steps = [_open(sealed) for sealed in rows]
    return TurnProgress(
        messages=[step["message"] for step in steps], build=steps[-1]["build"] if steps else None
    )


async def begin_turn(
    db: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    public_base_url: str,
    message_id: uuid.UUID,
    settings: TurnSettings | None,
) -> uuid.UUID:
    """Record the turn in the transaction that sets `is_running`; returns the turn's id.

    Without `settings` there is no turn to continue after a restart, only the queue: a worker
    that starts with the queue, or the turn of an agent client, which is gone by then.
    """
    turn_id = uuid.uuid4()
    now = datetime.now(timezone.utc)
    await db.merge(
        DashboardChatTurn(
            conversation_id=conversation_id,
            turn_id=turn_id,
            message_id=message_id,
            user_id=user_id,
            public_base_url=public_base_url,
            settings=None if settings is None else settings.model_dump(mode="json"),
            worker_id=WORKER_ID,
            recoveries=0,
            started_at=now,
            heartbeat_at=now,
        )
    )
    return turn_id


async def lock_turn(db: AsyncSession, conversation_id: uuid.UUID) -> DashboardChatTurn | None:
    """The conversation's turn row. Lock the conversation first, as every caller does."""
    return await db.get(
        DashboardChatTurn, conversation_id, with_for_update=True, populate_existing=True
    )


def runs_elsewhere(turn: DashboardChatTurn | None) -> bool:
    """Whether another process runs the conversation now."""
    return turn is not None and turn.worker_id != WORKER_ID


def is_silent(turn: DashboardChatTurn) -> bool:
    """Whether the process that runs the turn missed its last heartbeats."""
    quiet = datetime.now(timezone.utc) - turn.heartbeat_at
    return quiet > timedelta(seconds=2 * HEARTBEAT_SECONDS + 2)


def is_given_up(turn: DashboardChatTurn) -> bool:
    """Whether a turn was continued too often or is too old for its answer to be expected."""
    age = datetime.now(timezone.utc) - turn.started_at
    return turn.recoveries > MAX_RECOVERIES or age > MAX_TURN_AGE


async def end_turn(db: AsyncSession, conversation_id: uuid.UUID) -> bool:
    """Delete this process's row, with its steps, in the transaction that clears `is_running`.

    False when another process runs the conversation: its state is not this one's to change.
    """
    turn = await lock_turn(db, conversation_id)
    if runs_elsewhere(turn):
        return False
    if turn is not None:
        await db.delete(turn)
    return True


async def reply_saved(db: AsyncSession, conversation_id: uuid.UUID, turn_id: uuid.UUID) -> bool:
    """Leave only the queue for a restart, in the transaction that saves the reply.

    False when another process continued this turn: that one saves the reply.
    """
    turn = await lock_turn(db, conversation_id)
    if turn is None or turn.turn_id != turn_id:
        return True
    if runs_elsewhere(turn):
        return False
    turn.settings = None
    await db.execute(
        sa.delete(DashboardChatTurnStep).where(
            DashboardChatTurnStep.conversation_id == conversation_id
        )
    )
    return True
