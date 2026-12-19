"""Chat history: find conversations by title or message text, and their first request.

Search matches what a person wrote or read. Hidden markers, Heym's context chips, Heym Work's
context envelopes and attached file bodies are left out in SQL, with the same rules as
`chat_title.visible_text`, so a word that only appears inside a page context's instructions
does not list every page chat.
"""

import re
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import ColumnElement, Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DashboardConversation, DashboardMessage
from app.services.chat_title import visible_text

SEARCH_QUERY_MAX_CHARS = 200
SNIPPET_CHARS = 120
_SNIPPET_LEAD = 40
# Conversations started by something other than the person in Heym's or Work's Chat: their
# first message is that integration's instruction.
INTEGRATION_SOURCES = frozenset({"mcp", "a2a", "workflow"})

_HIDDEN_COMMENT_SQL = r"<!--.*?-->"
_TRAILING_CONTEXT_SQL = (
    r"(\[ATTACHED [A-Z ]+:|\[HEYM ANNOTATIONS\]|\[HEYM CONTEXT\]|<heym-work-[a-z-]+-context>).*$"
)


@dataclass(frozen=True)
class FirstRequestView:
    """What the conversation was started with, and whether a person wrote it."""

    text: str
    kind: Literal["user", "integration"]


def normalized_query(q: str | None) -> str | None:
    """The search text, or None for no search."""
    text = " ".join((q or "").split())[:SEARCH_QUERY_MAX_CHARS]
    return text or None


def _like_pattern(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _visible_content(column: ColumnElement[str]) -> ColumnElement[str]:
    """`visible_text` in SQL. Each pattern keeps one kind of quantifier (Postgres ARE)."""
    without_comments = func.regexp_replace(column, _HIDDEN_COMMENT_SQL, "", "g")
    return func.regexp_replace(without_comments, _TRAILING_CONTEXT_SQL, "")


def _message_matches(pattern: str) -> ColumnElement[bool]:
    # The plain ILIKE runs first and keeps the regular expressions to candidate rows.
    return DashboardMessage.content.ilike(pattern, escape="\\") & _visible_content(
        DashboardMessage.content
    ).ilike(pattern, escape="\\")


def with_search(query: Select, q: str) -> Select:
    """Keep the conversations whose title or any message's visible text contains `q`."""
    pattern = _like_pattern(q)
    message_hit = (
        select(DashboardMessage.id)
        .where(DashboardMessage.conversation_id == DashboardConversation.id)
        .where(_message_matches(pattern))
        .exists()
    )
    return query.where(or_(DashboardConversation.title.ilike(pattern, escape="\\"), message_hit))


def snippet(text: str, q: str) -> str:
    """About `SNIPPET_CHARS` of `text` around the first place `q` appears."""
    flat = " ".join(text.split())
    found = re.search(re.escape(q), flat, re.IGNORECASE)
    start = max(0, found.start() - _SNIPPET_LEAD) if found else 0
    end = min(len(flat), start + SNIPPET_CHARS)
    piece = flat[start:end].strip()
    return f"{'…' if start > 0 else ''}{piece}{'…' if end < len(flat) else ''}"


async def match_snippets(
    db: AsyncSession, conversation_ids: Sequence[uuid.UUID], q: str
) -> dict[uuid.UUID, str]:
    """For each conversation, a snippet of its earliest message that matches `q`."""
    if not conversation_ids:
        return {}
    rows = await db.execute(
        select(DashboardMessage.conversation_id, DashboardMessage.content)
        .where(DashboardMessage.conversation_id.in_(conversation_ids))
        .where(_message_matches(_like_pattern(q)))
        .order_by(DashboardMessage.conversation_id, DashboardMessage.created_at)
        .distinct(DashboardMessage.conversation_id)
    )
    return {row.conversation_id: snippet(visible_text(row.content), q) for row in rows}


def title_matches(title: str, q: str) -> bool:
    """Whether the title holds `q` (the list shows no snippet then)."""
    return re.search(re.escape(q), title, re.IGNORECASE) is not None


def first_request_of(
    conversation: DashboardConversation, messages: Sequence[DashboardMessage]
) -> FirstRequestView | None:
    """The request the conversation started with; None when nothing was recorded.

    The user's own words an integration passed come first. Otherwise the first user message:
    a person's in Heym's or Work's Chat, the integration's instruction for MCP, A2A and
    workflow conversations.
    """
    if conversation.first_request and conversation.first_request.strip():
        return FirstRequestView(text=conversation.first_request.strip(), kind="user")
    first = next((message for message in messages if message.role == "user"), None)
    if first is None:
        return None
    text = visible_text(first.content)
    if not text:
        return None
    kind: Literal["user", "integration"] = (
        "integration" if conversation.source in INTEGRATION_SOURCES else "user"
    )
    return FirstRequestView(text=text, kind=kind)
