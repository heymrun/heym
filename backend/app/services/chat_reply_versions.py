"""Regenerate a chat reply without repeating what it already did.

Regenerate runs the latest reply's turn again from the user message before it, and keeps every
answer as a version of that reply. The reply's own row in dashboard_messages always holds the
version it shows, so history, search, forks and the next turn read it as before; the
dashboard_message_versions table keeps all versions, the shown one included.

A reply's tool calls can change things: run a workflow, save one, add a board card. Asking the
same request again would do it again. When any version of a reply took such an action, its
regenerated turn gets read-only tools only, and the model is told what already happened. A
tool counts as read-only only when it is listed here, so a tool added later is treated as an
action until someone lists it.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, TypeVar

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DashboardMessage, DashboardMessageVersion
from app.services.chat_cleanup import CLEANUP_TOOL_NAMES, PENDING
from app.services.chat_steps import INTERNAL_STEPS

# Tools that only read. Everything else, including every `work_*` tool and any tool added
# later, is an action that a regenerated reply must not run again (but see REPEATABLE_CHAT_TOOLS).
READ_ONLY_CHAT_TOOLS = frozenset(
    {
        "list_workflows",
        "get_workflow_definition",
        "wait_for_execution_update",
        "get_analytics_stats",
        "get_analytics_breakdown",
        "get_llm_usage",
        "get_recent_executions",
        "get_workflow_run_history",
        "get_workflow_edit_history",
        "get_active_executions",
        "search_documentation",
        "get_global_variables",
        "get_teams",
        "get_schedule_events",
        "list_alerts",
        "get_alert_detail",
        "get_alert_events",
        "list_data_tables",
        "get_data_table",
        "list_data_table_rows",
        "list_dashboards",
        "list_workflow_folders",
        "list_knowledge_bases",
        "search_knowledge_base",
        "list_boards",
        "get_board",
        "get_board_tasks",
        "get_card_detail",
        "list_board_members",
        "get_user_memory",
        # Chat files: reading a Drive file or listing the workspace changes nothing.
        "list_files",
        "inspect_file",
        # Eval suites in build turns: reading suites, runs, agents and models.
        "list_eval_suites",
        "get_eval_suite",
        "get_eval_run",
        "list_eval_agents",
        "get_agent_baseline",
        "list_llm_models",
        # Only asks the user; the browser starts with their next message.
        "offer_browser_task",
        # Only asks whether to send a result.
        "offer_to_send",
    }
)

# A new picture beside the old one, nothing changed: regenerating a reply asks for exactly that.
REPEATABLE_CHAT_TOOLS = frozenset({"generate_image"})

# Their first call only asks; the step is then pending.
_ASKING_TOOLS = CLEANUP_TOOL_NAMES | {"run_once"}

REGENERATE_WHILE_RUNNING = "Wait for the reply to finish, or stop it, before regenerating it."
SWITCH_WHILE_RUNNING = "Wait for the reply to finish, or stop it, before switching versions."
REPLY_NOT_FOUND = "Reply not found"
VERSION_NOT_FOUND = "Version not found"
NOT_LATEST_REPLY = "Only the latest reply can be regenerated."
SWITCH_NOT_LATEST = "Versions can be switched on the latest reply only."
NO_REQUEST = "This reply has no message before it to answer again."
# The summary of a call this module refused; such a call took no action.
NOT_RUN_AGAIN = "Not run: an earlier version of this reply already took actions"

# The earlier answer the model sees, cut so a long report does not crowd the prompt.
_EARLIER_ANSWER_CHARS = 4000
# Hidden markers that keep a saved workflow's or eval suite's id in the conversation.
_HIDDEN_MARKER = re.compile(r"<!-- heym-(?:workflow|eval-suite)-id:[^>]*?-->")
_HIDDEN_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)


class StoredMessage(Protocol):
    """The fields of a stored chat message this module reads."""

    id: uuid.UUID
    role: str
    content: str


MessageT = TypeVar("MessageT", bound=StoredMessage)


def is_action_tool(name: str) -> bool:
    """Whether a tool can change something; anything not listed as read-only can."""
    return name not in READ_ONLY_CHAT_TOOLS and name not in INTERNAL_STEPS


def _took_action(call: Mapping[str, Any]) -> bool:
    name = str(call.get("name") or "")
    if name in _ASKING_TOOLS and call.get("status") == PENDING:
        # It only asked the user; nothing was deleted or run.
        return False
    return _is_locked(name) and call.get("response_summary") != NOT_RUN_AGAIN


def _is_locked(name: str) -> bool:
    """An action that a regenerated reply must not take a second time."""
    return is_action_tool(name) and name not in REPEATABLE_CHAT_TOOLS


def action_label(call: Mapping[str, Any]) -> str:
    """The step's label as the chat showed it, without its trailing ellipsis."""
    label = str(call.get("label") or call.get("name") or "").strip()
    for ellipsis in ("...", "…"):
        if label.endswith(ellipsis):
            return label[: -len(ellipsis)].rstrip()
    return label


def taken_actions(tool_call_lists: Iterable[Sequence[Any] | None]) -> list[str]:
    """The labels of the actions in these tool calls, each once, in order."""
    labels: list[str] = []
    for calls in tool_call_lists:
        for call in calls or ():
            if not isinstance(call, Mapping) or not _took_action(call):
                continue
            label = action_label(call)
            if label and label not in labels:
                labels.append(label)
    return labels


def hidden_markers(contents: Iterable[str]) -> list[str]:
    """The workflow and eval suite markers in these replies, each once, in order."""
    markers: list[str] = []
    for content in contents:
        for marker in _HIDDEN_MARKER.findall(content or ""):
            if marker not in markers:
                markers.append(marker)
    return markers


def with_markers(content: str, markers: Iterable[str]) -> str:
    """The reply with every earlier marker it lacks, so later turns still find those ids."""
    for marker in markers:
        if marker not in content:
            content += f"\n{marker}"
    return content


def _answer_text(content: str) -> str:
    text = _HIDDEN_COMMENT.sub("", content or "").strip()
    if len(text) <= _EARLIER_ANSWER_CHARS:
        return text
    return text[:_EARLIER_ANSWER_CHARS].rstrip() + "…"


@dataclass(frozen=True)
class EarlierReply:
    """What the versions of a reply already said and did, for the turn that regenerates it."""

    answer: str = ""
    actions: tuple[str, ...] = ()
    markers: tuple[str, ...] = ()
    tool_call_lists: tuple[Sequence[Any] | None, ...] = field(default=(), repr=False)

    @classmethod
    def of(
        cls, reply: DashboardMessage, versions: Sequence[DashboardMessageVersion]
    ) -> EarlierReply:
        """Every version counts, so a third version is as careful as the second."""
        lists = (reply.tool_calls, *(version.tool_calls for version in versions))
        contents = (reply.content, *(version.content for version in versions))
        return cls(
            answer=_answer_text(reply.content),
            actions=tuple(taken_actions(lists)),
            markers=tuple(hidden_markers(contents)),
            tool_call_lists=lists,
        )

    @property
    def locks_actions(self) -> bool:
        """True when an earlier version acted, so this turn may only read."""
        return bool(self.actions)

    def allows(self, name: str) -> bool:
        return not self.locks_actions or not _is_locked(name)

    def filter_tools(self, tools: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
        """The tool schemas this turn may offer the model."""
        return [tool for tool in tools if self.allows(str(tool["function"]["name"]))]

    def refusal(self, name: str) -> str:
        """The tool result for a call this turn may not run."""
        return json.dumps(
            {
                "status": "not_run",
                "error": (
                    f"{name} was not run. An earlier version of this reply already took "
                    "actions, and a regenerated reply only reads. Tell the user what was "
                    "already done; they can ask for more in a new message."
                ),
            }
        )

    def prompt_block(self) -> str:
        """What the model is told about the regenerated reply."""
        lines = [
            "",
            "",
            "## Regenerating your previous answer",
            "The user asked for a new version of your answer to their latest message: they "
            "want a different answer, not the same one again. Answer the same request from the "
            "conversation above with new wording and structure, and fix anything the earlier "
            "version got wrong or left out. Keep the facts correct and the same language.",
        ]
        if self.answer:
            lines += [
                "Your earlier version, for reference only. Do not copy it:",
                "<earlier_answer>",
                self.answer,
                "</earlier_answer>",
            ]
        if self.actions:
            lines.append(
                "An earlier version already took these actions. They happened and must not "
                "happen again:"
            )
            lines += [f"- {label}" for label in self.actions]
            lines.append(
                "Tools that change anything are switched off for this answer; read-only tools "
                "still work. Build on what those actions did. Do not say you did anything new. "
                "If more is needed, say what the user can ask for in a new message."
            )
        return "\n".join(lines)


def regenerable_reply(
    messages: Sequence[MessageT], message_id: uuid.UUID
) -> tuple[MessageT, MessageT] | str:
    """The reply and the user message it answers, or why it cannot be regenerated.

    `messages` is the conversation in order. Only the latest message can be regenerated, and
    only when it is a reply with a user message before it.
    """
    index = next((i for i, message in enumerate(messages) if message.id == message_id), None)
    if index is None or messages[index].role != "assistant":
        return REPLY_NOT_FOUND
    if index != len(messages) - 1:
        return NOT_LATEST_REPLY
    request = next((m for m in reversed(messages[:index]) if m.role == "user"), None)
    if request is None:
        return NO_REQUEST
    return messages[index], request


async def reply_versions(db: AsyncSession, message_id: uuid.UUID) -> list[DashboardMessageVersion]:
    """Every stored version of a reply, first to last."""
    result = await db.execute(
        select(DashboardMessageVersion)
        .where(DashboardMessageVersion.message_id == message_id)
        .order_by(DashboardMessageVersion.position)
    )
    return list(result.scalars().all())


def keep_shown_version(db: AsyncSession, reply: DashboardMessage) -> None:
    """Store the shown answer as version 1 before the reply is first regenerated."""
    if reply.version_count:
        return
    db.add(
        DashboardMessageVersion(
            id=uuid.uuid4(),
            message_id=reply.id,
            position=1,
            content=reply.content,
            tool_calls=reply.tool_calls,
            created_at=reply.created_at,
        )
    )
    reply.version = 1
    reply.version_count = 1


def add_version(
    db: AsyncSession,
    reply: DashboardMessage,
    content: str,
    tool_calls: list[dict] | None,
    saved_at: datetime,
    started_at: datetime | None = None,
) -> int:
    """Store a new answer as the reply's newest version and show it; returns its number.

    `started_at` is when the regenerate began; the version's time is counted from it.
    """
    position = (reply.version_count or 0) + 1
    db.add(
        DashboardMessageVersion(
            id=uuid.uuid4(),
            message_id=reply.id,
            position=position,
            content=content,
            tool_calls=tool_calls,
            created_at=saved_at,
            reply_started_at=started_at,
        )
    )
    reply.content = content
    reply.tool_calls = tool_calls
    reply.created_at = saved_at
    reply.reply_started_at = started_at
    reply.version = position
    reply.version_count = position
    reply.next_prompt = None
    return position


def show_version(reply: DashboardMessage, version: DashboardMessageVersion) -> None:
    """Show another stored version; the next turn reads this one."""
    reply.content = version.content
    reply.tool_calls = version.tool_calls
    reply.created_at = version.created_at
    reply.reply_started_at = version.reply_started_at
    reply.version = version.position
    # The suggestion followed the other version.
    reply.next_prompt = None
