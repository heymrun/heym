"""The chat session a generated file came from, kept in the file's metadata.

A run a chat turn starts carries the conversation as its LLM session. While one of its nodes
runs, every file saved gets `metadata_json["session_id"]`, so a shared conversation (a Heym
Work Space) can find the files its turns made. Files saved outside such a run are unchanged.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import event

from app.db.models import GeneratedFile

SESSION_KEY = "session_id"
# A file Chat's own file tools saved. Not `session_id`: Heym Work shares every file that carries a
# Space conversation there with the Space's team.
CHAT_CONVERSATION_KEY = "chat_conversation_id"
_session: ContextVar[str | None] = ContextVar("generated_file_session", default=None)


def current_session() -> str | None:
    """The chat session files saved now belong to, if any."""
    return _session.get()


@contextmanager
def files_from_session(session_id: str | None) -> Iterator[None]:
    """Files saved inside the block carry `session_id`."""
    token = _session.set(session_id)
    try:
        yield
    finally:
        _session.reset(token)


@event.listens_for(GeneratedFile, "before_insert")
def stamp_session(_mapper: Any, _connection: Any, target: GeneratedFile) -> None:
    """Add the current session to a new file's metadata; a session already there is kept."""
    session_id = _session.get()
    metadata = dict(target.metadata_json or {})
    if session_id and SESSION_KEY not in metadata:
        metadata[SESSION_KEY] = session_id
        target.metadata_json = metadata
