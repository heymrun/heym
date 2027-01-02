from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncGenerator, Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from threading import Event
from typing import Annotated, Any

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy.orm.attributes import flag_modified

from app.api.ai_assistant import (
    _ATTACHMENT_ROUTING_INSTRUCTIONS,
    DASHBOARD_CHAT_SYSTEM_PROMPT,
    MAX_DASHBOARD_CHAT_HISTORY,
    FileAttachment,
    _build_user_message,
    _format_workflows_for_prompt,
    get_workflows_for_user_with_inputs,
    resolve_model_binding,
    stream_dashboard_chat,
)
from app.api.chat_browser import (
    ChatBrowserTools,
    browser_agents_block,
    browser_prompt_block,
    decide_send,
    switch_auto_approve,
)
from app.api.chat_build import ChatBuildSession
from app.api.chat_files import ChatFileTools
from app.api.chat_knowledge_bases import (
    knowledge_base_clarification_prompt,
    knowledge_bases_prompt_block,
)
from app.api.chat_pictures import shown_pictures
from app.api.chat_work import ChatWorkTools
from app.api.deps import get_current_user, get_current_user_id, get_db, get_token_client
from app.api.workflows import get_workflow_for_user
from app.db.models import (
    LLM_CREDENTIAL_TYPES,
    DashboardChatQueueItem,
    DashboardChatQuickPrompts,
    DashboardChatTurn,
    DashboardConversation,
    DashboardMessage,
    DashboardMessageVersion,
    TeamMember,
    User,
)
from app.db.session import async_session_maker
from app.models.chat_schemas import (
    BrowserAutoApproveRequest,
    BrowserDecisionRequest,
    ChatProjectRename,
    ContextSummaryResponse,
    ConversationCreate,
    ConversationDetailResponse,
    ConversationFork,
    ConversationForkResponse,
    ConversationListResponse,
    ConversationResponse,
    ConversationTitleGenerate,
    ConversationUpdate,
    FirstRequest,
    InstructionsDraftRequest,
    InstructionsDraftResponse,
    MessageCreate,
    MessageResponse,
    NextPromptRequest,
    NextPromptResponse,
    ProgressSummaryRequest,
    ProgressSummaryResponse,
    QueuedMessageResponse,
    QueuedMessageUpdate,
    QuickPromptsResponse,
    QuickPromptsUpdate,
    ReplyRegenerate,
    ReplyRegenerateResponse,
    ReplyVersionSelect,
    SendMessageResponse,
)
from app.services import chat_task_registry as registry
from app.services import chat_turns
from app.services.board_access import reachable_board_ids
from app.services.chat_access import (
    SPACE_CONVERSATION_SOURCE,
    conversation_access_clause,
    conversation_delete_clause,
)
from app.services.chat_attachments import MAX_CHAT_ATTACHMENTS, stored_attachments
from app.services.chat_browser.approval import stop_questions
from app.services.chat_browser.frames import read_frame
from app.services.chat_build_mode import BuildRequest
from app.services.chat_cleanup import AskedReply, saved_workflow_ids
from app.services.chat_history import INTERRUPTED_TURN_INSTRUCTIONS, messages_for_chat_turn
from app.services.chat_history_search import (
    SEARCH_QUERY_MAX_CHARS,
    first_request_of,
    match_snippets,
    normalized_query,
    title_matches,
    with_search,
)
from app.services.chat_image_input import is_image
from app.services.chat_instructions_draft import draft_instructions, draft_prompt
from app.services.chat_message_edit import (
    EDIT_NOT_FOUND,
    EDIT_WHILE_RUNNING,
    FORK_POINT_ROLES,
    carried_attachments,
    messages_from_edit,
    split_attachment_block,
)
from app.services.chat_next_prompt import generate_next_prompt, suggestion_context
from app.services.chat_progress_summary import (
    messages_after,
    summary_prompt,
    write_progress_summary,
)
from app.services.chat_reply_record import (
    RECOVERED_EVENT,
    ReplyRecord,
    event_payload,
    stop_running_steps,
)
from app.services.chat_reply_versions import (
    REGENERATE_WHILE_RUNNING,
    REPLY_NOT_FOUND,
    SWITCH_NOT_LATEST,
    SWITCH_WHILE_RUNNING,
    VERSION_NOT_FOUND,
    EarlierReply,
    add_version,
    hidden_markers,
    keep_shown_version,
    regenerable_reply,
    reply_versions,
    show_version,
    taken_actions,
    with_markers,
)
from app.services.chat_run_once import may_offer_to_send, read_agreement
from app.services.chat_skill_turn import conversation_skill_names
from app.services.chat_title import (
    DEFAULT_CONVERSATION_TITLE,
    fallback_title,
    generate_intent_title,
)
from app.services.chat_turns import TurnJournal, TurnProgress, TurnSettings, TurnTakenOver
from app.services.credential_access import get_accessible_credential
from app.services.credential_catalog import CredentialPromptMode, build_credentials_prompt
from app.services.credential_setup import CredentialFormTool
from app.services.drive_file_access import get_accessible_file
from app.services.encryption import decrypt_config
from app.services.file_sandbox.chat_workspaces import (
    delete_all_chat_workspaces,
    delete_chat_workspace,
)
from app.services.heym_agent.errors import AgentError
from app.services.heym_agent.links import (
    WorkflowLink,
    absolutize_workflow_links,
    eval_suite_link,
    strip_hidden_markers,
    workflow_link,
)
from app.services.heym_agent.turn import AgentOutcome, AgentTurnResult, outcome_of
from app.services.heym_chat_node import TEMPORARY_CONVERSATION_SOURCE
from app.services.hitl_service import build_public_base_url
from app.services.image_models import only_draws
from app.services.llm_trace import LLMTraceContext, record_llm_trace
from app.services.mcp_elicitation import MCPClientChannel
from app.services.prompt_suite_service import owned_suite_name
from app.services.run_history import record_run_history
from app.services.streamed_operations import run_ai_operation
from app.services.work_integration import WORK_CLIENT
from app.services.workflow_access import user_can_write_workflow

router = APIRouter()
NOTHING_TO_SUMMARIZE = "Nothing was said since the last summary."
logger = logging.getLogger(__name__)

# Conversations Heym Work started (`dashboard_conversations.client`).
WORK_CONVERSATION_CLIENT = WORK_CLIENT
# How long a finished turn waits for its conversation's title before it reports done, so open
# streams receive the title. The title is still saved when it comes later.
TITLE_WAIT_SECONDS = 8.0
# How long deleting a conversation waits for its running turn to stop before it deletes.
DELETE_STOP_WAIT_SECONDS = 10.0
DEFAULT_QUICK_PROMPTS: list[str] = [
    "List my workflows",
    "Show recent runs",
    "Show analytics today",
    "What's on my schedule?",
    "Run a workflow",
    "Show my teams",
    "Create a workflow",
]
MAX_QUICK_PROMPTS = 7
MAX_PROMPT_LENGTH = 200
CHAT_STREAM_KEEPALIVE_SECONDS = 10.0
CLARIFY_FENCE = "```heym-clarify"


@dataclass(frozen=True)
class ChatTurn:
    content: str
    credential_id: uuid.UUID
    model: str
    # Each attachment as stored, in the order it was attached.
    attachments: list[dict]
    # UI turns open the credential dialog; MCP turns open a Heym page instead.
    credential_mode: CredentialPromptMode = CredentialPromptMode.ASK_AND_CREATE
    # Set when the turn may build (chat build mode); None keeps the classic chat.
    build: BuildRequest | None = None
    # MCP turns: opens credential forms on Heym's own page (`request_credential_form`).
    credential_form: CredentialFormTool | None = None
    # Agent turns: told about every stream event, so MCP and A2A clients can report progress.
    on_event: Callable[[dict], Awaitable[None]] | None = None
    # A2A turns: tags this turn's messages with their task, for the task's history.
    a2a_task_id: uuid.UUID | None = None
    interrupted: bool = False
    # Who wrote the message; the turn runs as this person (None: the worker's user).
    author_id: uuid.UUID | None = None
    # Regenerate: the latest reply this turn answers again, as a new version of it.
    regenerate_of: uuid.UUID | None = None
    # Off for A2A and the Heym node: an unasked cleanup question would leave a finished task
    # waiting for an answer.
    offer_cleanup: bool = True
    # The client can show and answer the browser's question before a form is sent.
    browser_approval: bool = False
    # The client also shows a form for what only the user can enter, such as a password.
    browser_input: bool = False
    # The client shows a browser task the reply offers, and sends it on a yes.
    browser_offer: bool = False
    # The turn's row (`chat_turns.py`), which lets it continue after a restart, and the reply's id.
    turn_id: uuid.UUID | None = None
    reply_id: uuid.UUID | None = None
    # Set when the turn goes on after a restart.
    resumed: ResumedTurn | None = None


@dataclass(frozen=True)
class ResumedTurn:
    """How far a turn was when the process that ran it went away."""

    progress: TurnProgress
    reply: ReplyRecord
    started_at: datetime


@dataclass(frozen=True)
class ChatTurnResult:
    paused_for_clarification: bool
    assistant_message_id: uuid.UUID
    stop_worker: bool = False
    # Ids from this turn's own `workflow_created` events, never from the model's text.
    saved_workflow_ids: tuple[str, ...] = ()
    # Ids from this turn's own `eval_suite_saved` events, never from the model's text.
    saved_eval_suite_ids: tuple[str, ...] = ()


def _queued_message_response(item: DashboardChatQueueItem) -> QueuedMessageResponse:
    names = [str(data["name"]) for data in stored_attachments(item.attachment) if data.get("name")]
    return QueuedMessageResponse(
        id=item.id,
        content=item.content,
        credential_id=item.credential_id,
        model=item.model,
        attachment_name=names[0] if names else None,
        attachment_names=names,
        author_user_id=item.author_user_id,
        created_at=item.created_at,
        updated_at=item.updated_at,
    )


def _message_response(message: DashboardMessage) -> MessageResponse:
    return MessageResponse.model_validate(message)


def _written_by(
    messages: Sequence[DashboardMessage], user_id: uuid.UUID, *, shared: bool
) -> list[str]:
    """This user's own messages, oldest first; in a team's conversation the others' stay out."""
    return [
        message.content
        for message in messages
        if message.role == "user"
        and (message.author_user_id == user_id or (message.author_user_id is None and not shared))
    ]


def _asked_before(messages: Sequence[DashboardMessage]) -> AskedReply:
    """What the reply right before the latest user message asked to delete, if anything."""
    for index in range(len(messages) - 1, 0, -1):
        if messages[index].role == "user":
            before = messages[index - 1]
            if before.role == "assistant":
                return AskedReply.of(before.content, before.tool_calls)
            break
    return AskedReply()


def _has_clarify_block(content: str) -> bool:
    return CLARIFY_FENCE in content


async def _publish_payload_with_message_id(
    conv_id: str,
    chunk: str,
    assistant_message_id: uuid.UUID,
) -> None:
    if not chunk.startswith("data: "):
        await registry.publish(conv_id, chunk)
        return
    try:
        payload = json.loads(chunk[6:].strip())
    except json.JSONDecodeError:
        await registry.publish(conv_id, chunk)
        return
    if payload.get("type") == "done":
        return
    payload["message_id"] = str(assistant_message_id)
    await registry.publish(conv_id, payload)


def _saved_at_field(saved_at: datetime | None) -> dict[str, str]:
    """The saved reply's time for `assistant_done`, so the live view shows the stored time."""
    return {"created_at": saved_at.isoformat()} if saved_at is not None else {}


async def _clear_queue_items(
    db: AsyncSession,
    conversation_id: uuid.UUID,
) -> None:
    await db.execute(
        delete(DashboardChatQueueItem).where(
            DashboardChatQueueItem.conversation_id == conversation_id
        )
    )


async def _stop_queue(db: AsyncSession, conversation: DashboardConversation) -> str:
    """Clear a solo queue; keep a team's and pause it. Returns the event to publish."""
    if conversation.team_id is None:
        await _clear_queue_items(db, conversation.id)
        return "queue_cleared"
    latest = await db.execute(
        select(DashboardMessage.id)
        .where(DashboardMessage.conversation_id == conversation.id)
        .order_by(DashboardMessage.created_at.desc())
        .limit(1)
    )
    conversation.queue_paused_by_message_id = latest.scalar_one_or_none()
    return "queue_paused"


@dataclass(frozen=True)
class SystemPromptParts:
    full_system_prompt: str
    base_system_prompt: str
    workflows_block: str
    user_rules: str
    credentials_block: str = ""
    build_block: str = ""
    build_reference: str = ""
    workflows: tuple[dict[str, Any], ...] = ()
    knowledge_bases_block: str = ""


async def _assemble_system_prompt_parts(
    user: User,
    db: AsyncSession,
    *,
    include_attachment_instructions: bool,
    credential_mode: CredentialPromptMode = CredentialPromptMode.ASK_AND_CREATE,
    allow_knowledge_base_creation: bool = True,
    build_reference: str = "",
    file_rules: str = "",
    conversation_instructions: str = "",
) -> SystemPromptParts:
    """The turn's system prompt, fixed parts first so providers can cache the longest prefix."""
    workflows = await get_workflows_for_user_with_inputs(db, user.id)
    workflows_block = _format_workflows_for_prompt(workflows)
    knowledge_bases_block = await knowledge_bases_prompt_block(db, user.id)
    if credential_mode is CredentialPromptMode.ASK_AND_CREATE:
        knowledge_bases_block += knowledge_base_clarification_prompt(
            allow_create=allow_knowledge_base_creation
        )
    user_rules = (user.user_rules or "").strip()
    credentials_block = (
        ""
        if credential_mode is CredentialPromptMode.OFF
        else await build_credentials_prompt(db, user.id, credential_mode)
    )

    system_prompt = DASHBOARD_CHAT_SYSTEM_PROMPT
    system_prompt += build_reference + file_rules
    if workflows_block:
        system_prompt = (
            system_prompt
            + "\n\nAvailable workflows (always check these first when user asks for information):\n"
            + workflows_block
        )
    system_prompt += knowledge_bases_block
    system_prompt += credentials_block
    if user_rules:
        system_prompt = (
            system_prompt
            + "\n\nUser preferences / custom instructions (follow these when relevant):\n"
            + user_rules
        )
    conversation_block = conversation_instructions.strip()
    if conversation_block:
        system_prompt += (
            "\n\nInstructions for this conversation (set for a team that shares it):\n"
            + conversation_block
        )
        user_rules = f"{user_rules}\n\n{conversation_block}".strip()
    if include_attachment_instructions:
        system_prompt = system_prompt + "\n\n" + _ATTACHMENT_ROUTING_INSTRUCTIONS

    return SystemPromptParts(
        full_system_prompt=system_prompt,
        base_system_prompt=DASHBOARD_CHAT_SYSTEM_PROMPT,
        workflows_block=workflows_block,
        user_rules=user_rules,
        credentials_block=credentials_block,
        build_reference=build_reference,
        workflows=tuple(workflows),
        knowledge_bases_block=knowledge_bases_block,
    )


async def _get_conversation_or_404(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
    *,
    for_update: bool = False,
    for_delete: bool = False,
) -> DashboardConversation:
    """A conversation the user may open; with `for_delete`, one they may delete."""
    query = select(DashboardConversation).where(
        DashboardConversation.id == conversation_id,
        conversation_delete_clause(user_id) if for_delete else conversation_access_clause(user_id),
    )
    if for_update:
        query = query.with_for_update()
    result = await db.execute(query)
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


async def _require_team_member(db: AsyncSession, team_id: uuid.UUID, user_id: uuid.UUID) -> None:
    found = await db.execute(
        select(TeamMember.id).where(TeamMember.team_id == team_id, TeamMember.user_id == user_id)
    )
    if found.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="You are not a member of this team"
        )


# Maps an in-progress conversation id to the cancel Event and asyncio task of its
# background chat coroutine. In-process only: works for the single-worker dev/self-host
# setup. A multi-worker deployment would need to broadcast the cancel via the
# Postgres-backed registry.
_cancel_events: dict[str, Event] = {}
_chat_tasks: dict[str, "asyncio.Task[None]"] = {}
# Conversations whose worker stops here because the turn goes on in another process. It then
# leaves everything as it is: the reply, the queue and the stream belong to the other one.
_handed_over: set[str] = set()
# Conversations an agent client's turn runs in. Its client waits here, so it is never handed over.
_agent_turns: set[str] = set()
# Workers still stopping their predecessor and claiming the requested queue item.
_queue_interrupt_tasks: set[asyncio.Task[None]] = set()


def request_chat_cancel(conv_id: str) -> bool:
    """Stop a running background chat task immediately. Returns True if one was found.

    Sets the cooperative cancel Event (checked at tool boundaries) AND cancels the
    asyncio task so an in-flight LLM/tool `await` is interrupted right away instead of
    finishing the current request first. A browser that waits for its user is stopped in
    whichever worker it runs: it would wait for minutes.
    """
    stop_questions(conv_id)
    found = False
    event = _cancel_events.get(conv_id)
    if event is not None:
        event.set()
        found = True
    task = _chat_tasks.get(conv_id)
    if task is not None and not task.done():
        task.cancel()
        found = True
    return found


async def hand_over(conv_ids: Collection[str], timeout: float) -> None:
    """Stop these conversations' workers without a trace, for another process to go on."""
    stopping: set[asyncio.Task[None]] = set()
    for conv_id in conv_ids:
        task = _chat_tasks.get(conv_id)
        if task is None or task.done() or conv_id in _agent_turns:
            continue
        stopping.add(task)
        if task.cancelling():
            # The user stopped it, and it is saving what it wrote.
            continue
        _handed_over.add(conv_id)
        event = _cancel_events.get(conv_id)
        if event is not None:
            event.set()
        task.cancel()
    if stopping:
        await asyncio.wait(stopping, timeout=timeout)


def running_here() -> list[str]:
    """The conversations a worker of this process runs."""
    return [conv_id for conv_id, task in _chat_tasks.items() if not task.done()]


def _gives_way(conv_id: str, stopped: asyncio.CancelledError) -> bool:
    return isinstance(stopped, TurnTakenOver) or conv_id in _handed_over


async def _stop_turn_before_delete(*conv_ids: str) -> None:
    """Stop conversations' running turns, as Stop does, and let them finish before deleting.

    Without this the model and its tools kept working (saving and test-running workflows)
    for a conversation that no longer existed, then failed to save the reply. The cancel
    event also stops a workflow test run the turn started, at its next node.
    """
    running: set[asyncio.Task[None]] = set()
    for conv_id in conv_ids:
        task = _chat_tasks.get(conv_id)
        request_chat_cancel(conv_id)
        if task is not None and not task.done():
            running.add(task)
    if running:
        await asyncio.wait(running, timeout=DELETE_STOP_WAIT_SECONDS)


# The model call naming each new conversation, while it runs.
_title_tasks: dict[str, "asyncio.Task[None]"] = {}


def _start_intent_title(
    conv_id: str,
    user_id: uuid.UUID,
    credential_id: uuid.UUID,
    model: str,
    text: str,
    provisional: str,
) -> None:
    """Name the conversation after what `text` asks for, beside its first turn.

    It runs on its own task: stopping the turn does not stop it, and a slow model never
    holds up the reply. A model that only draws would draw the title, so its conversations
    keep the first words of the message.
    """
    if only_draws(model):
        return
    task = asyncio.create_task(
        _write_intent_title(conv_id, user_id, credential_id, model, text, provisional)
    )
    _title_tasks[conv_id] = task

    def forget(done: "asyncio.Task[None]") -> None:
        if _title_tasks.get(conv_id) is done:
            _title_tasks.pop(conv_id, None)

    task.add_done_callback(forget)


async def _write_intent_title(
    conv_id: str,
    user_id: uuid.UUID,
    credential_id: uuid.UUID,
    model: str,
    text: str,
    provisional: str,
) -> None:
    """Replace the provisional title with the model's, unless the user renamed it meanwhile."""
    try:
        async with async_session_maker() as db:
            credential = await get_accessible_credential(db, credential_id, user_id)
        if credential is None:
            return
        title = await generate_intent_title(credential, user_id, model, text, conv_id)
        if not title or title == provisional:
            return
        async with async_session_maker() as db:
            result = await db.execute(
                update(DashboardConversation)
                .where(
                    DashboardConversation.id == uuid.UUID(conv_id),
                    # A rename in between wins: only the title Heym set is replaced.
                    DashboardConversation.title == provisional,
                )
                # Naming a conversation does not move it in the list.
                .values(title=title, updated_at=DashboardConversation.updated_at)
            )
            await db.commit()
        if result.rowcount:
            await registry.publish(conv_id, {"type": "title", "title": title})
    except Exception:  # noqa: BLE001 - a title never breaks a conversation
        logger.warning("Could not save the title of conversation %s", conv_id, exc_info=True)


# Next-message suggestions being asked, by reply id: a request while a finished turn is still
# asking waits for that answer instead of asking the model again.
_next_prompt_tasks: dict[str, "asyncio.Task[str | None]"] = {}


def _start_next_prompt(
    conv_id: str,
    message_id: uuid.UUID,
    user_id: uuid.UUID,
    credential_id: uuid.UUID,
    model: str,
    *,
    chat_only: bool = False,
) -> "asyncio.Task[str | None]":
    """Ask once for the suggestion after a reply, or join the asking already under way."""
    key = str(message_id)
    task = _next_prompt_tasks.get(key)
    if task is None or task.done():
        task = asyncio.create_task(
            _write_next_prompt(conv_id, message_id, user_id, credential_id, model, chat_only)
        )
        _next_prompt_tasks[key] = task

        def _forget(done: "asyncio.Task[str | None]") -> None:
            if _next_prompt_tasks.get(key) is done:
                _next_prompt_tasks.pop(key, None)

        task.add_done_callback(_forget)
    return task


async def _write_next_prompt(
    conv_id: str,
    message_id: uuid.UUID,
    user_id: uuid.UUID,
    credential_id: uuid.UUID,
    model: str,
    chat_only: bool,
) -> str | None:
    """The suggestion after the conversation's latest reply, kept on the reply.

    `chat_only`: a turn that just finished asks only for conversations people read in the
    Chat tab or Heym Work, not for MCP, A2A, workflow or Space conversations.
    """
    try:
        async with async_session_maker() as db:
            conv_uuid = uuid.UUID(conv_id)
            if chat_only:
                conversation = await db.get(DashboardConversation, conv_uuid)
                if conversation is None or conversation.source != "chat" or conversation.team_id:
                    return None
            messages = await _ordered_messages(db, conv_uuid)
            if not messages or messages[-1].id != message_id:
                return None
            reply = messages[-1]
            if reply.next_prompt is not None:
                return reply.next_prompt or None
            context = suggestion_context(messages)
            if context is None or only_draws(model):
                return None
            credential = await get_accessible_credential(db, credential_id, user_id)
            if credential is None or credential.type not in LLM_CREDENTIAL_TYPES:
                return None
            asked_about = reply.content
        suggestion = await generate_next_prompt(
            credential, user_id, model, context, session_id=conv_id
        )
        if suggestion is None:
            return None
        async with async_session_maker() as db:
            # Only for the answer it read: a regenerate or a version switch clears it.
            await db.execute(
                update(DashboardMessage)
                .where(
                    DashboardMessage.id == message_id,
                    DashboardMessage.next_prompt.is_(None),
                    DashboardMessage.content == asked_about,
                )
                .values(next_prompt=suggestion)
            )
            await db.commit()
        return suggestion or None
    except Exception:  # noqa: BLE001 - a suggestion never breaks the chat
        logger.warning("Next prompt suggestion failed for conv_id=%s", conv_id, exc_info=True)
        return None


def _suggest_after_worker(
    conv_id: str, turn: ChatTurn | None, result: ChatTurnResult | None, user_id: uuid.UUID
) -> None:
    """After the last turn of a run, ask for the next message while nobody may be watching.

    A reply that finished in the background then shows its suggestion as soon as the chat is
    opened. Nothing is asked after a stop, a questions card or a turn that saved no reply.
    """
    if turn is None or result is None or result.stop_worker or result.paused_for_clarification:
        return
    _start_next_prompt(
        conv_id,
        result.assistant_message_id,
        turn.author_id or user_id,
        turn.credential_id,
        turn.model,
        chat_only=True,
    )


async def _wait_for_title(conv_id: str) -> None:
    """Give a conversation's title a few seconds, so open streams receive it with the reply."""
    task = _title_tasks.get(conv_id)
    if task is not None and not task.done():
        await asyncio.wait({task}, timeout=TITLE_WAIT_SECONDS)


async def _notify_turn_event(on_event: Callable[[dict], Awaitable[None]], payload: dict) -> None:
    """Tell an agent client about a stream event; a broken client never stops the turn."""
    try:
        await on_event(payload)
    except Exception:  # noqa: BLE001 - progress is best effort
        logger.warning("Agent progress callback failed", exc_info=True)


async def _run_chat_turn(
    conv_id: str,
    user_id: uuid.UUID,
    turn: ChatTurn,
    public_base_url: str,
) -> ChatTurnResult:
    """Stream and persist one assistant turn for a conversation worker.

    A regenerate turn (`turn.regenerate_of`) answers the request before the latest reply again
    and saves the answer as that reply's newest version, under the reply's own id.
    """
    conv_uuid = uuid.UUID(conv_id)
    assistant_message_id = turn.regenerate_of or turn.reply_id or uuid.uuid4()
    reply_record = turn.resumed.reply if turn.resumed is not None else ReplyRecord()
    journal = TurnJournal(
        conv_uuid, turn.turn_id, turn.resumed.progress if turn.resumed is not None else None
    )
    started = time.monotonic()
    started_at = turn.resumed.started_at if turn.resumed is not None else datetime.now(timezone.utc)
    stream_started = False
    trace_context = LLMTraceContext(
        user_id=user_id,
        credential_id=turn.credential_id,
        node_label="Dashboard Chat",
        source="dashboard_chat",
        session_id=conv_id,
    )
    history: list[dict[str, str]] = []
    # Regenerate: what the reply's versions already said and did.
    earlier: EarlierReply | None = None

    try:
        async with async_session_maker() as db:
            user_result = await db.execute(select(User).where(User.id == user_id))
            user = user_result.scalar_one_or_none()
            if user is None:
                await registry.publish(conv_id, {"type": "error", "text": "User not found"})
                return ChatTurnResult(False, assistant_message_id, stop_worker=True)

            credential = await get_accessible_credential(db, turn.credential_id, user_id)
            if credential is None:
                await registry.publish(conv_id, {"type": "error", "text": "Credential not found"})
                return ChatTurnResult(False, assistant_message_id, stop_worker=True)

            config = decrypt_config(credential.encrypted_config)

            attachments = [FileAttachment.model_validate(data) for data in turn.attachments]

            msg_result = await db.execute(
                select(DashboardMessage)
                .where(DashboardMessage.conversation_id == conv_uuid)
                .order_by(DashboardMessage.created_at)
            )
            all_messages = msg_result.scalars().all()
            if turn.regenerate_of is not None:
                reply = next((m for m in all_messages if m.id == turn.regenerate_of), None)
                if reply is None:
                    await registry.publish(conv_id, {"type": "error", "text": REPLY_NOT_FOUND})
                    return ChatTurnResult(False, assistant_message_id, stop_worker=True)
                earlier = EarlierReply.of(reply, await reply_versions(db, reply.id))
                # The model answers the request again, without the reply it replaces.
                all_messages = [m for m in all_messages if m.id != reply.id]
            conversation_row = await db.get(DashboardConversation, conv_uuid)
            team_id = conversation_row.team_id if conversation_row is not None else None
            author_names: dict[uuid.UUID, str] | None = None
            if team_id is not None:
                author_ids = {m.author_user_id for m in all_messages if m.author_user_id}
                if author_ids:
                    named = await db.execute(
                        select(User.id, User.name, User.email).where(User.id.in_(author_ids))
                    )
                    author_names = {row.id: row.name or row.email for row in named}
            history = messages_for_chat_turn(
                all_messages, interrupted=turn.interrupted, author_names=author_names
            )
            if len(history) > MAX_DASHBOARD_CHAT_HISTORY:
                history = history[-MAX_DASHBOARD_CHAT_HISTORY:]

            trace_context = LLMTraceContext(
                user_id=user_id,
                credential_id=credential.id,
                workflow_id=None,
                node_label="Dashboard Chat",
                source="dashboard_chat",
                session_id=conv_id,
            )

            cancel_event = _cancel_events.get(conv_id)
            if cancel_event is None:
                cancel_event = Event()
                _cancel_events[conv_id] = cancel_event

            build: ChatBuildSession | None = None
            if turn.build is not None:
                build = ChatBuildSession(
                    db=db,
                    user=user,
                    request=turn.build,
                    selected_credential=credential,
                    model=turn.model,
                    credential_mode=turn.credential_mode,
                    public_base_url=public_base_url,
                    cancel_event=cancel_event,
                    llm_session_id=conv_id,
                    attachments=attachments,
                    credential_form=turn.credential_form,
                    conversation_id=conv_uuid,
                    earlier_skill_names=conversation_skill_names(
                        message.content for message in all_messages if message.role == "user"
                    ),
                    team_id=team_id,
                    saved_workflow_ids=[
                        *saved_workflow_ids(
                            message.content
                            for message in all_messages
                            if message.role == "assistant"
                        ),
                        *reply_record.workflow_ids,
                    ],
                    asked=_asked_before(all_messages),
                    offer_cleanup=turn.offer_cleanup,
                    agreement=read_agreement(all_messages),
                    may_offer_to_send=may_offer_to_send(all_messages),
                )
                build.follow(journal)
            files = ChatFileTools(
                user=user,
                conversation_id=conv_uuid,
                allow_python=build is None or build.python_allowed,
                team_id=team_id,
            )
            parts = await _assemble_system_prompt_parts(
                user,
                db,
                include_attachment_instructions=bool(turn.attachments),
                credential_mode=turn.credential_mode,
                allow_knowledge_base_creation=turn.build is not None and not turn.build.skill_only,
                build_reference=build.reference() if build is not None else "",
                file_rules=files.instructions()
                + browser_prompt_block(
                    approval=turn.browser_approval,
                    user_fills=turn.browser_input,
                    offer=turn.browser_offer,
                ),
                conversation_instructions=(
                    (conversation_row.instructions or "") if conversation_row else ""
                ),
            )
            if build is not None:
                build_block = await build.prompt(list(parts.workflows))
                parts = replace(
                    parts,
                    full_system_prompt=parts.full_system_prompt + build_block,
                    build_block=build_block,
                )
            if turn.credential_form is not None:
                forms_block = await turn.credential_form.conversation_forms_prompt()
                parts = replace(parts, full_system_prompt=parts.full_system_prompt + forms_block)
            agents_block = await browser_agents_block(
                db, user.id, turn.content, called_only=team_id is not None
            )
            if agents_block:
                parts = replace(parts, full_system_prompt=parts.full_system_prompt + agents_block)
            workspace_block = await asyncio.to_thread(files.workspace_block)
            workspace_block += await asyncio.to_thread(files.restored_block)
            if workspace_block:
                parts = replace(
                    parts, full_system_prompt=parts.full_system_prompt + workspace_block
                )
            if build is not None:
                parts = replace(
                    parts,
                    full_system_prompt=parts.full_system_prompt + await build.context_block(),
                )
            work = await ChatWorkTools.load(db, user, conversation_id=conv_uuid)
            if work is not None:
                parts = replace(
                    parts, full_system_prompt=parts.full_system_prompt + work.prompt_block()
                )

            if turn.interrupted:
                parts = replace(
                    parts,
                    full_system_prompt=parts.full_system_prompt + INTERRUPTED_TURN_INSTRUCTIONS,
                )
            if earlier is not None:
                parts = replace(
                    parts, full_system_prompt=parts.full_system_prompt + earlier.prompt_block()
                )
            # A Model Router decision is a blocking model call; keep it off the event loop.
            client, provider, model, trace_context = await asyncio.to_thread(
                resolve_model_binding,
                credential,
                config,
                turn.model,
                session_id=conv_id,
                trace_context=trace_context,
                system_prompt=parts.full_system_prompt,
                message=turn.content,
            )

            files.pictures.use_model(
                client, model, provider, message=turn.content, trace_context=trace_context
            )
            if only_draws(model):
                # It refuses tools and sees no conversation: the message is what to draw.
                stream = stream_dashboard_chat(
                    files.pictures.drawing_client(
                        turn.content,
                        [str(a.file_id) for a in attachments if a.file_id and is_image(a.mime)],
                        history,
                    ),
                    model,
                    "",
                    list(history[-1:]),
                    db,
                    user,
                    provider,
                    public_base_url,
                    # The picture has its own trace; no other model call is made.
                    None,
                    cancel_event,
                    files=files,
                    repeat_guard=earlier,
                    team_id=team_id,
                    journal=journal,
                )
            else:
                stream = stream_dashboard_chat(
                    client,
                    model,
                    parts.full_system_prompt,
                    list(history),
                    db,
                    user,
                    provider,
                    public_base_url,
                    trace_context,
                    cancel_event,
                    attachments,
                    credential,
                    system_prompt_parts=parts,
                    credential_mode=turn.credential_mode,
                    build=build,
                    files=files,
                    work=work,
                    browser=ChatBrowserTools(
                        user=user,
                        conversation_id=conv_uuid,
                        client=client,
                        model=model,
                        provider=provider,
                        cancel_event=cancel_event,
                        trace_context=trace_context,
                        team_id=team_id,
                        approval=turn.browser_approval,
                        user_fills=turn.browser_input,
                        offer=turn.browser_offer,
                        user_messages=_written_by(
                            all_messages, user.id, shared=team_id is not None
                        ),
                    ),
                    repeat_guard=earlier,
                    team_id=team_id,
                    journal=journal,
                )

            stream_started = True
            async for chunk in stream:
                payload = event_payload(chunk)
                reply_record.add(payload)
                if turn.on_event is not None and payload:
                    await _notify_turn_event(turn.on_event, payload)
                await _publish_payload_with_message_id(conv_id, chunk, assistant_message_id)

            if conv_id in _handed_over:
                # A tool caught the cancellation; the reply is not finished.
                raise TurnTakenOver
            assistant_content = reply_record.content
            tool_calls_for_message = reply_record.tool_calls
            paused_for_clarification = _has_clarify_block(assistant_content)
            saved_at: datetime | None = None
            reply_fields: dict[str, Any] = {}
            if assistant_content or tool_calls_for_message:
                # Explicit: the column default is the transaction start, i.e. the turn start.
                saved_at = datetime.now(timezone.utc)
                reply_fields = await _store_reply(
                    db,
                    turn,
                    assistant_message_id,
                    conv_uuid,
                    assistant_content,
                    tool_calls_for_message or None,
                    saved_at,
                    earlier,
                    started_at,
                )

            conv_result = await db.execute(
                select(DashboardConversation).where(DashboardConversation.id == conv_uuid)
            )
            conversation = conv_result.scalar_one_or_none()
            if conversation is not None:
                conversation.has_unread = True
                if paused_for_clarification:
                    conversation.is_running = False
                    conversation.queue_paused_by_message_id = assistant_message_id
            if turn.turn_id is not None:
                await db.flush()
                if not await chat_turns.reply_saved(db, conv_uuid, turn.turn_id):
                    raise TurnTakenOver
            await db.commit()
            await _wait_for_title(conv_id)
            await registry.publish(
                conv_id,
                {
                    "type": "assistant_done",
                    "message_id": str(assistant_message_id),
                    "paused_for_clarification": paused_for_clarification,
                    **_saved_at_field(saved_at),
                    **reply_fields,
                },
            )
            return ChatTurnResult(
                paused_for_clarification,
                assistant_message_id,
                saved_workflow_ids=tuple(reply_record.workflow_ids),
                saved_eval_suite_ids=tuple(reply_record.eval_suite_ids),
            )

    except asyncio.CancelledError as stopped:
        if _gives_way(conv_id, stopped):
            raise
        if not stream_started:
            elapsed_ms = round((time.monotonic() - started) * 1000, 2)
            record_llm_trace(
                context=trace_context,
                request_type="chat.completions",
                request={
                    "model": turn.model,
                    "messages": history or [{"role": "user", "content": turn.content}],
                },
                response={"cancelled": True, "text": "", "turn_timings": []},
                model=turn.model,
                elapsed_ms=elapsed_ms,
            )
            record_run_history(
                user_id=user_id,
                run_type="dashboard_chat",
                workflow_id=None,
                inputs={"message": turn.content},
                outputs={"text": ""},
                status="cancelled",
                execution_time_ms=elapsed_ms,
                trigger_source="dashboard_chat",
            )
        assistant_content = reply_record.content
        tool_calls_for_message = reply_record.tool_calls
        stop_running_steps(tool_calls_for_message, "Cancelled")
        cancelled_saved_at: datetime | None = None
        cancelled_fields: dict[str, Any] = {}
        async with async_session_maker() as cancel_db:
            if assistant_content or tool_calls_for_message:
                cancelled_saved_at = datetime.now(timezone.utc)
                cancelled_fields = await _store_reply(
                    cancel_db,
                    turn,
                    assistant_message_id,
                    conv_uuid,
                    assistant_content,
                    tool_calls_for_message or None,
                    cancelled_saved_at,
                    earlier,
                    started_at,
                )
            conv_result = await cancel_db.execute(
                select(DashboardConversation).where(DashboardConversation.id == conv_uuid)
            )
            conversation = conv_result.scalar_one_or_none()
            owns_worker = _worker_has_ownership(conv_id)
            stop_event = "queue_cleared"
            if conversation is not None and owns_worker:
                conversation.is_running = False
                conversation.queue_paused_by_message_id = None
                await cancel_db.flush()
                stop_event = await _stop_queue(cancel_db, conversation)
                await chat_turns.end_turn(cancel_db, conv_uuid)
            elif owns_worker:
                await _clear_queue_items(cancel_db, conv_uuid)
            await cancel_db.commit()
        if owns_worker:
            await registry.publish(conv_id, {"type": stop_event})
        await registry.publish(
            conv_id,
            {
                "type": "assistant_done",
                "message_id": str(assistant_message_id),
                "cancelled": True,
                **_saved_at_field(cancelled_saved_at),
                **cancelled_fields,
            },
        )
        raise


async def _store_reply(
    db: AsyncSession,
    turn: ChatTurn,
    message_id: uuid.UUID,
    conv_uuid: uuid.UUID,
    content: str,
    tool_calls: list[dict] | None,
    saved_at: datetime,
    earlier: EarlierReply | None,
    started_at: datetime,
) -> dict[str, Any]:
    """Save the turn's reply; returns what `assistant_done` adds about it.

    A regenerated reply becomes the newest version of the reply it answers again. It keeps
    the workflow and eval suite markers of the earlier versions: those were saved, and later
    turns find them by these ids. It also keeps when the regenerate started, so its time is
    counted from there and not from the question.
    """
    if turn.regenerate_of is None:
        db.add(
            DashboardMessage(
                id=message_id,
                conversation_id=conv_uuid,
                role="assistant",
                content=content,
                created_at=saved_at,
                tool_calls=tool_calls,
                a2a_task_id=turn.a2a_task_id,
            )
        )
        return {"taken_actions": taken_actions([tool_calls])}
    reply = await db.get(DashboardMessage, turn.regenerate_of)
    if reply is None:
        return {}
    markers = earlier.markers if earlier is not None else tuple(hidden_markers([reply.content]))
    position = add_version(
        db, reply, with_markers(content, markers), tool_calls, saved_at, started_at
    )
    earlier_lists = earlier.tool_call_lists if earlier is not None else ()
    return {
        "version": position,
        "version_count": position,
        "reply_started_at": started_at.isoformat(),
        "taken_actions": taken_actions([*earlier_lists, tool_calls]),
    }


async def _dequeue_next_turn(conv_id: str, item_id: uuid.UUID | None = None) -> ChatTurn | None:
    conv_uuid = uuid.UUID(conv_id)
    async with async_session_maker() as db:
        conv_result = await db.execute(
            select(DashboardConversation)
            .where(DashboardConversation.id == conv_uuid)
            .with_for_update()
        )
        conversation = conv_result.scalar_one_or_none()
        if conversation is None:
            return None
        row = await chat_turns.lock_turn(db, conv_uuid)
        if chat_turns.runs_elsewhere(row):
            raise TurnTakenOver
        if conversation.queue_paused_by_message_id is not None:
            conversation.is_running = False
            if row is not None:
                await db.delete(row)
            await db.commit()
            return None

        item_query = select(DashboardChatQueueItem).where(
            DashboardChatQueueItem.conversation_id == conv_uuid
        )
        if item_id is not None:
            item_query = item_query.where(DashboardChatQueueItem.id == item_id)
        item_result = await db.execute(
            item_query.order_by(DashboardChatQueueItem.created_at, DashboardChatQueueItem.id).limit(
                1
            )
        )
        item = item_result.scalar_one_or_none()
        if item is None:
            conversation.is_running = False
            if row is not None:
                await db.delete(row)
            await db.commit()
            return None

        queued_attachments = stored_attachments(item.attachment)
        user_message_data = _build_user_message(
            item.content, [FileAttachment.model_validate(data) for data in queued_attachments]
        )
        message_created_at = datetime.now(timezone.utc)
        user_message = DashboardMessage(
            id=uuid.uuid4(),
            conversation_id=conv_uuid,
            role="user",
            content=user_message_data["content"],
            created_at=message_created_at,
            author_user_id=item.author_user_id,
        )
        db.add(user_message)
        await db.flush()
        if item.allow_build:
            queued_build: BuildRequest | None = BuildRequest(
                target_workflow_id=item.build_target_workflow_id
            )
        elif item.allow_skill_write:
            queued_build = BuildRequest(
                target_workflow_id=item.build_target_workflow_id, skill_only=True
            )
        else:
            queued_build = None
        turn = ChatTurn(
            content=item.content,
            credential_id=item.credential_id,
            model=item.model,
            attachments=queued_attachments,
            build=queued_build,
            author_id=item.author_user_id,
            browser_approval=item.browser_approval,
            browser_input=item.browser_input,
            browser_offer=item.browser_offer,
            reply_id=uuid.uuid4(),
            # Picked by hand, it starts right after the reply it interrupted.
            interrupted=item_id is not None,
        )
        if row is not None:
            turn = await _with_turn_row(db, turn, conv_uuid, row.user_id, row.public_base_url)
        queued_item_id = item.id
        await db.delete(item)
        conversation.is_running = True
        conversation.has_unread = False
        conversation.last_credential_id = turn.credential_id
        conversation.last_model = turn.model
        await db.commit()
        await db.refresh(user_message)

    await registry.publish(
        conv_id,
        {
            "type": "queued_message_started",
            "queued_message_id": str(queued_item_id),
            "user_message": _message_response(user_message).model_dump(mode="json"),
        },
    )
    return turn


async def _with_turn_row(
    db: AsyncSession,
    turn: ChatTurn,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    public_base_url: str,
) -> ChatTurn:
    """Record the turn in the transaction that starts it, so a restart can continue it."""
    settings = TurnSettings(
        credential_id=turn.credential_id,
        model=turn.model,
        allow_build=turn.build is not None and not turn.build.skill_only,
        skill_only=turn.build is not None and turn.build.skill_only,
        build_target_workflow_id=turn.build.target_workflow_id if turn.build else None,
        author_id=turn.author_id,
        regenerate_of=turn.regenerate_of,
        interrupted=turn.interrupted,
        browser_approval=turn.browser_approval,
        browser_input=turn.browser_input,
        browser_offer=turn.browser_offer,
    ).with_files(turn.attachments)
    turn_id = await chat_turns.begin_turn(
        db,
        conversation_id=conversation_id,
        user_id=user_id,
        public_base_url=public_base_url,
        message_id=turn.regenerate_of or turn.reply_id or uuid.uuid4(),
        settings=settings,
    )
    return replace(turn, turn_id=turn_id)


async def _begin_queue(
    db: AsyncSession, conversation_id: uuid.UUID, user_id: uuid.UUID, public_base_url: str
) -> None:
    """Record a worker with no turn a restart could continue: only the queue goes on then."""
    await chat_turns.begin_turn(
        db,
        conversation_id=conversation_id,
        user_id=user_id,
        public_base_url=public_base_url,
        message_id=uuid.uuid4(),
        settings=None,
    )


def _worker_has_ownership(conv_id: str) -> bool:
    """Return True if the current task owns the conversation worker slot."""
    current = asyncio.current_task()
    active_task = _chat_tasks.get(conv_id)
    return active_task is None or active_task is current


async def _finish_worker_state(conv_id: str) -> bool:
    """Free the conversation. False when another process runs it by now."""
    async with async_session_maker() as db:
        conv_uuid = uuid.UUID(conv_id)
        result = await db.execute(
            select(DashboardConversation)
            .where(DashboardConversation.id == conv_uuid)
            .with_for_update()
        )
        conversation = result.scalar_one_or_none()
        if conversation is not None and _worker_has_ownership(conv_id):
            if not await chat_turns.end_turn(db, conv_uuid):
                return False
            if conversation.queue_paused_by_message_id is None:
                conversation.is_running = False
        await db.commit()
    return True


async def _fail_worker(conv_id: str) -> None:
    """After a worker crashed: free the conversation, clear its queue and tell the stream."""
    async with async_session_maker() as err_db:
        conv_uuid = uuid.UUID(conv_id)
        await err_db.execute(
            sa.text(
                "UPDATE dashboard_conversations SET is_running = false WHERE id = CAST(:id AS uuid)"
            ),
            {"id": conv_id},
        )
        if not await chat_turns.end_turn(err_db, conv_uuid):
            return
        await _clear_queue_items(err_db, conv_uuid)
        await err_db.commit()
    await registry.publish(
        conv_id, f"data: {json.dumps({'type': 'error', 'text': 'Processing failed'})}\n\n"
    )
    await registry.publish(conv_id, {"type": "queue_cleared"})
    await registry.finish(conv_id)


async def _process_chat(
    conv_id: str,
    user_id: uuid.UUID,
    content: str,
    credential_id: uuid.UUID,
    model: str,
    attachments: list[dict],
    public_base_url: str,
    build: BuildRequest | None = None,
    regenerate_of: uuid.UUID | None = None,
    browser_approval: bool = False,
    browser_input: bool = False,
    browser_offer: bool = False,
    turn_id: uuid.UUID | None = None,
    reply_id: uuid.UUID | None = None,
) -> None:
    """Background coroutine: streams assistant replies and drains queued messages.

    With `regenerate_of`, the first turn answers the request before that reply again.
    """
    turn = ChatTurn(
        content=content,
        credential_id=credential_id,
        model=model,
        attachments=attachments,
        build=build,
        regenerate_of=regenerate_of,
        browser_approval=browser_approval,
        browser_input=browser_input,
        browser_offer=browser_offer,
        turn_id=turn_id,
        reply_id=reply_id,
    )
    await _process_turns(conv_id, user_id, turn, public_base_url)


async def _process_turns(
    conv_id: str, user_id: uuid.UUID, turn: ChatTurn | None, public_base_url: str
) -> None:
    """Run a turn, then the queued ones."""
    if not await registry.has_task(conv_id) or not _worker_has_ownership(conv_id):
        return

    cancel_event = Event()
    _cancel_events[conv_id] = cancel_event
    last_turn: ChatTurn | None = None
    result: ChatTurnResult | None = None
    try:
        while turn is not None:
            last_turn = turn
            result = await _run_chat_turn(conv_id, turn.author_id or user_id, turn, public_base_url)
            if result.stop_worker or result.paused_for_clarification:
                break
            turn = await _dequeue_next_turn(conv_id)
        if not await _finish_worker_state(conv_id):
            raise TurnTakenOver
        _suggest_after_worker(conv_id, last_turn, result, user_id)
        if _worker_has_ownership(conv_id):
            await registry.finish(conv_id)
    except asyncio.CancelledError as stopped:
        if _worker_has_ownership(conv_id) and not _gives_way(conv_id, stopped):
            await registry.finish(conv_id)
        return
    except Exception:
        logger.exception("Background chat task failed for conv_id=%s", conv_id)
        if _worker_has_ownership(conv_id):
            await _fail_worker(conv_id)
    finally:
        if _worker_has_ownership(conv_id):
            if (
                _cancel_events.get(conv_id) is cancel_event
                or _chat_tasks.get(conv_id) is asyncio.current_task()
            ):
                _cancel_events.pop(conv_id, None)
            if _chat_tasks.get(conv_id) is asyncio.current_task():
                _chat_tasks.pop(conv_id, None)
            _handed_over.discard(conv_id)


async def _process_chat_queue(
    conv_id: str,
    user_id: uuid.UUID,
    public_base_url: str,
    first_item_id: uuid.UUID | None = None,
    interrupted_task: asyncio.Task[None] | None = None,
) -> None:
    """Drain the queue, optionally stopping a predecessor and starting a chosen item."""
    if not await registry.has_task(conv_id) or not _worker_has_ownership(conv_id):
        return

    cancel_event = Event()
    _cancel_events[conv_id] = cancel_event
    turn_started = False
    try:
        if interrupted_task is not None:
            try:
                await asyncio.shield(interrupted_task)
            except asyncio.CancelledError:
                current = asyncio.current_task()
                if current is not None and current.cancelling():
                    raise
        if not _worker_has_ownership(conv_id):
            return
        turn = (
            await _dequeue_next_turn(conv_id, first_item_id)
            if first_item_id is not None
            else await _dequeue_next_turn(conv_id)
        )
        _queue_interrupt_tasks.discard(asyncio.current_task())
        last_turn: ChatTurn | None = None
        result: ChatTurnResult | None = None
        while turn is not None:
            turn_started = True
            last_turn = turn
            result = await _run_chat_turn(conv_id, turn.author_id or user_id, turn, public_base_url)
            turn_started = False
            if result.stop_worker or result.paused_for_clarification:
                break
            turn = await _dequeue_next_turn(conv_id)
        if not await _finish_worker_state(conv_id):
            raise TurnTakenOver
        _suggest_after_worker(conv_id, last_turn, result, user_id)
        if _worker_has_ownership(conv_id):
            await registry.finish(conv_id)
    except asyncio.CancelledError as stopped:
        if _worker_has_ownership(conv_id) and not _gives_way(conv_id, stopped):
            if not turn_started:
                # Stop can arrive while the previous worker is persisting its partial reply.
                async with async_session_maker() as cancel_db:
                    conversation = await cancel_db.get(
                        DashboardConversation, uuid.UUID(conv_id), with_for_update=True
                    )
                    stop_event = "queue_cleared"
                    if conversation is not None:
                        conversation.is_running = False
                        conversation.queue_paused_by_message_id = None
                        stop_event = await _stop_queue(cancel_db, conversation)
                        await chat_turns.end_turn(cancel_db, conversation.id)
                    await cancel_db.commit()
                await registry.publish(conv_id, {"type": stop_event})
            await registry.finish(conv_id)
        return
    except Exception:
        logger.exception("Background queued chat task failed for conv_id=%s", conv_id)
        if _worker_has_ownership(conv_id):
            await _fail_worker(conv_id)
    finally:
        _queue_interrupt_tasks.discard(asyncio.current_task())
        if _worker_has_ownership(conv_id):
            if (
                _cancel_events.get(conv_id) is cancel_event
                or _chat_tasks.get(conv_id) is asyncio.current_task()
            ):
                _cancel_events.pop(conv_id, None)
            if _chat_tasks.get(conv_id) is asyncio.current_task():
                _chat_tasks.pop(conv_id, None)
            _handed_over.discard(conv_id)


@dataclass(frozen=True)
class _UnfinishedReply:
    """What `_save_unfinished_reply` wrote to the database, for the final stream events."""

    message_id: uuid.UUID
    saved_at: datetime | None
    reply_fields: dict[str, Any]
    note: str = ""


async def _save_unfinished_reply(
    db: AsyncSession, row: DashboardChatTurn, record: ReplyRecord, note: str = ""
) -> _UnfinishedReply:
    """Save what the user already saw of a reply whose process is gone and that ends here."""
    stop_running_steps(record.tool_calls, "Cancelled")
    content = record.content + note
    regenerate_of = row.settings.get("regenerate_of") if row.settings is not None else None
    regenerate_id = uuid.UUID(regenerate_of) if regenerate_of else None
    message_id = regenerate_id or row.message_id
    if row.settings is None or not (content or record.tool_calls):
        return _UnfinishedReply(message_id, None, {})
    earlier: EarlierReply | None = None
    if regenerate_id is not None:
        reply = await db.get(DashboardMessage, regenerate_id)
        if reply is None:
            return _UnfinishedReply(message_id, None, {})
        earlier = EarlierReply.of(reply, await reply_versions(db, reply.id))
    saved_at = datetime.now(timezone.utc)
    reply_fields = await _store_reply(
        db,
        ChatTurn(
            content="",
            credential_id=uuid.UUID(row.settings["credential_id"]),
            model=row.settings["model"],
            attachments=[],
            regenerate_of=regenerate_id,
        ),
        message_id,
        row.conversation_id,
        content,
        record.tool_calls or None,
        saved_at,
        earlier,
        row.started_at,
    )
    return _UnfinishedReply(message_id, saved_at, reply_fields, note)


async def _finish_unfinished_turn(
    db: AsyncSession,
    row: DashboardChatTurn,
    record: ReplyRecord,
    note: str = "",
    *,
    stop_event: str | None = None,
) -> None:
    """Save what the user saw of an ended turn, delete its row, and close its stream."""
    conv_id = str(row.conversation_id)
    saved = await _save_unfinished_reply(db, row, record, note)
    await db.delete(row)
    await db.commit()
    if stop_event is not None:
        await registry.publish(conv_id, {"type": stop_event})
    message_id = str(saved.message_id)
    if saved.note:
        await registry.publish(
            conv_id, {"type": "content", "text": saved.note, "message_id": message_id}
        )
    await registry.publish(
        conv_id,
        {
            "type": "assistant_done",
            "message_id": message_id,
            "cancelled": True,
            **_saved_at_field(saved.saved_at),
            **saved.reply_fields,
        },
    )
    await registry.finish(conv_id)


async def _recorded_reply(row: DashboardChatTurn) -> ReplyRecord:
    chunks = await registry.stored_events(str(row.conversation_id))
    return ReplyRecord.replay(chunks, str(row.message_id))


async def continue_turn(conversation_id: uuid.UUID) -> None:
    """Go on with a conversation whose process is gone; this one has claimed its row.

    The model gets everything it had asked its tools and learned, so it goes on from there. A
    call the restart cut off is answered with that, and the model decides whether to repeat it.
    """
    conv_id = str(conversation_id)
    async with async_session_maker() as db:
        conversation = await db.get(DashboardConversation, conversation_id, with_for_update=True)
        row = await chat_turns.lock_turn(db, conversation_id)
        if conversation is None or row is None or chat_turns.runs_elsewhere(row):
            return
        user_id, public_base_url = row.user_id, row.public_base_url
        stop_questions(conv_id)
        await registry.drop_finished_events(conv_id)
        if not conversation.is_running:
            # Stopped after its process had gone.
            await _finish_unfinished_turn(db, row, await _recorded_reply(row))
            return
        turn: ChatTurn | None = None
        if row.settings is not None:
            record = await _recorded_reply(row)
            try:
                turn = await _interrupted_turn(db, row, record)
            except chat_turns.UNREADABLE:
                logger.warning("Could not read the interrupted turn of %s", conv_id, exc_info=True)
            if turn is None:
                await _give_up_turn(db, conversation, row, record)
                return
        await db.commit()

    if turn is None:
        worker = _process_chat_queue(conv_id, user_id, public_base_url)
    else:
        recovered = {
            "type": RECOVERED_EVENT,
            "message_id": str(turn.regenerate_of or turn.reply_id),
        }
        turn.resumed.reply.add(recovered)
        await registry.publish(conv_id, recovered)
        worker = _process_turns(conv_id, user_id, turn, public_base_url)
    _chat_tasks[conv_id] = asyncio.create_task(worker)


async def _interrupted_turn(
    db: AsyncSession, row: DashboardChatTurn, record: ReplyRecord
) -> ChatTurn | None:
    """The turn as it was, with what it had done. None when it cannot or should not go on."""
    if chat_turns.is_given_up(row):
        return None
    settings = TurnSettings.model_validate(row.settings)
    messages = await _ordered_messages(db, row.conversation_id)
    if settings.regenerate_of is not None:
        position = next(
            (i for i, message in enumerate(messages) if message.id == settings.regenerate_of), 0
        )
        messages = messages[:position]
    question = next((message for message in reversed(messages) if message.role == "user"), None)
    if question is None:
        return None
    progress = await chat_turns.read_progress(db, row.conversation_id, row.turn_id)
    progress.answer_open_calls({str(call.get("id")) for call in record.tool_calls})
    drive_files = await _request_drive_files(
        db, settings.author_id or row.user_id, question.content
    )
    return ChatTurn(
        content=split_attachment_block(question.content)[0],
        credential_id=settings.credential_id,
        model=settings.model,
        attachments=[*drive_files, *settings.open_files()],
        build=BuildRequest(
            target_workflow_id=settings.build_target_workflow_id, skill_only=settings.skill_only
        )
        if settings.allow_build or settings.skill_only
        else None,
        interrupted=settings.interrupted,
        author_id=settings.author_id,
        regenerate_of=settings.regenerate_of,
        browser_approval=settings.browser_approval,
        browser_input=settings.browser_input,
        browser_offer=settings.browser_offer,
        turn_id=row.turn_id,
        reply_id=row.message_id,
        resumed=ResumedTurn(progress, record, row.started_at),
    )


async def _give_up_turn(
    db: AsyncSession,
    conversation: DashboardConversation,
    row: DashboardChatTurn,
    record: ReplyRecord,
) -> None:
    """End a turn that cannot go on: keep what the user saw and say that it stopped there."""
    conversation.is_running = False
    conversation.has_unread = True
    await db.flush()
    stop_event = await _stop_queue(db, conversation)
    await _finish_unfinished_turn(db, row, record, chat_turns.GIVEN_UP_NOTE, stop_event=stop_event)


MCP_CONVERSATION_SOURCE = "mcp"
A2A_CONVERSATION_SOURCE = "a2a"


async def _get_or_create_agent_conversation(
    db: AsyncSession,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID | None,
    *,
    source: str = MCP_CONVERSATION_SOURCE,
    client_label: str | None = None,
    for_update: bool = False,
) -> tuple[DashboardConversation, bool]:
    """Resolve the conversation an agent turn writes into.

    Returns the conversation and whether it was just created, so the caller
    knows if the turn should also generate a title. A new conversation records
    `client_label`, the MCP client that started it ("claude", "chatgpt"), when known.
    """
    if conversation_id is not None:
        query = select(DashboardConversation).where(
            DashboardConversation.id == conversation_id,
            DashboardConversation.user_id == user_id,
        )
        if for_update:
            query = query.with_for_update()
        result = await db.execute(query)
        conversation = result.scalar_one_or_none()
        if conversation is None:
            raise AgentError("conversation_id does not match a conversation you can access.")
        return conversation, False

    conversation = DashboardConversation(
        id=uuid.uuid4(),
        user_id=user_id,
        title=DEFAULT_CONVERSATION_TITLE,
        source=source,
        client=client_label,
    )
    db.add(conversation)
    return conversation, True


async def create_agent_conversation(user_id: uuid.UUID, source: str) -> uuid.UUID:
    """Start an empty conversation for an agent client that needs its id before the turn."""
    async with async_session_maker() as db:
        conversation, _ = await _get_or_create_agent_conversation(db, user_id, None, source=source)
        await db.commit()
        return conversation.id


async def run_agent_chat_turn(
    *,
    user_id: uuid.UUID,
    message: str,
    conversation_id: uuid.UUID | None,
    credential_id: uuid.UUID,
    model: str,
    public_base_url: str,
    client: MCPClientChannel | None = None,
    source: str = MCP_CONVERSATION_SOURCE,
    on_event: Callable[[dict], Awaitable[None]] | None = None,
    a2a_task_id: uuid.UUID | None = None,
    user_request: str | None = None,
) -> AgentTurnResult:
    """Run one dashboard chat turn for the Heym Agent (MCP `heym_chat` or A2A).

    Reuses the Chat tab's turn worker so agent-driven turns stream to any open Chat
    tab and persist messages, tool calls, and clarification pauses identically.
    `client` lets a credential form open in the user's browser while the turn waits.
    The turn runs as its own task, registered like a Chat tab turn, so Stop in the
    Chat tab and A2A `CancelTask` interrupt it right away.

    On the conversation's first turn, `user_request` (the user's own words, when the
    client passed them) is kept as its first request and names it; otherwise the
    integration's `message` does.
    """
    async with async_session_maker() as db:
        conversation, is_new = await _get_or_create_agent_conversation(
            db,
            user_id,
            conversation_id,
            source=source,
            client_label=client.client if client is not None else None,
            for_update=True,
        )
        if conversation.is_running:
            raise AgentError(
                "This conversation is already running. Wait for it to finish, or omit "
                "conversation_id to start a new one."
            )

        conv_uuid = conversation.id
        first_turn = is_new or conversation.title == DEFAULT_CONVERSATION_TITLE
        title_text = (user_request or message) if first_turn else ""
        provisional = fallback_title(title_text) if first_turn else DEFAULT_CONVERSATION_TITLE
        if first_turn and user_request and not conversation.first_request:
            conversation.first_request = user_request
        if provisional != DEFAULT_CONVERSATION_TITLE:
            conversation.title = provisional
        user_message = _build_user_message(message)
        db.add(
            DashboardMessage(
                id=uuid.uuid4(),
                conversation_id=conv_uuid,
                role="user",
                content=user_message["content"],
                created_at=datetime.now(timezone.utc),
                a2a_task_id=a2a_task_id,
            )
        )
        conversation.is_running = True
        conversation.has_unread = False
        conversation.queue_paused_by_message_id = None
        conversation.last_credential_id = credential_id
        conversation.last_model = model
        await db.flush()
        await _begin_queue(db, conv_uuid, user_id, public_base_url)
        await db.commit()

    conv_id = str(conv_uuid)
    credential_form = CredentialFormTool(
        user_id=user_id,
        conversation_id=conv_uuid,
        public_base_url=public_base_url,
        client=client,
    )
    turn = ChatTurn(
        content=message,
        credential_id=credential_id,
        model=model,
        attachments=[],
        credential_mode=CredentialPromptMode.ASK_AND_LINK,
        # Agent turns exist only while the agent is enabled, and they always build.
        build=BuildRequest(),
        credential_form=credential_form,
        on_event=on_event,
        a2a_task_id=a2a_task_id,
        offer_cleanup=source == MCP_CONVERSATION_SOURCE,
    )
    await registry.create_task(conv_id)
    if provisional != DEFAULT_CONVERSATION_TITLE:
        await registry.publish(conv_id, {"type": "title", "title": provisional})
        _start_intent_title(conv_id, user_id, credential_id, model, title_text, provisional)
    turn_task = asyncio.create_task(_run_chat_turn(conv_id, user_id, turn, public_base_url))
    _chat_tasks[conv_id] = turn_task
    _agent_turns.add(conv_id)
    cancelled = False
    try:
        result = await turn_task
    except asyncio.CancelledError:
        current = asyncio.current_task()
        if current is not None and current.cancelling():
            raise
        cancelled = True
    finally:
        if _chat_tasks.get(conv_id) is turn_task:
            _chat_tasks.pop(conv_id, None)
        _cancel_events.pop(conv_id, None)
        _agent_turns.discard(conv_id)
        if await _finish_worker_state(conv_id):
            await registry.finish(conv_id)

    if cancelled:
        return AgentTurnResult(
            conversation_id=conv_uuid,
            text="The turn was canceled.",
            tool_names=[],
            outcome=AgentOutcome.CANCELED,
        )

    async with async_session_maker() as db:
        msg_result = await db.execute(
            select(DashboardMessage).where(DashboardMessage.id == result.assistant_message_id)
        )
        assistant_message = msg_result.scalar_one_or_none()
        workflow_links = await _saved_workflow_links(
            db, user_id, result.saved_workflow_ids, public_base_url
        )
        eval_suite_links = await _saved_eval_suite_links(
            db, user_id, result.saved_eval_suite_ids, public_base_url
        )

    if assistant_message is None:
        raise AgentError("The assistant did not produce a reply. Try again.")

    tool_calls = assistant_message.tool_calls or []
    tool_names = [str(call.get("name") or "") for call in tool_calls if call.get("name")]
    verified = any(
        call.get("name") == "finish" and call.get("status") == "success" for call in tool_calls
    )
    form_urls = tuple(credential_form.waiting_urls)
    return AgentTurnResult(
        conversation_id=conv_uuid,
        text=absolutize_workflow_links(
            strip_hidden_markers(assistant_message.content), public_base_url
        ),
        tool_names=tool_names,
        outcome=outcome_of(
            cancelled=False,
            form_urls=form_urls,
            paused_for_clarification=result.paused_for_clarification,
        ),
        verified=verified,
        picture_ids=tuple(shown_pictures(assistant_message.content)),
        credential_form_urls=form_urls,
        workflow_links=workflow_links,
        eval_suite_links=eval_suite_links,
    )


async def _saved_eval_suite_links(
    db: AsyncSession,
    user_id: uuid.UUID,
    suite_ids: tuple[str, ...],
    public_base_url: str,
) -> tuple[WorkflowLink, ...]:
    """Evals links for the suites a turn saved, limited to ones the user still owns."""
    links: list[WorkflowLink] = []
    for raw_id in suite_ids:
        try:
            suite_id = uuid.UUID(raw_id)
        except ValueError:
            continue
        name = await owned_suite_name(db, suite_id, user_id)
        if name is not None:
            links.append(eval_suite_link(public_base_url, suite_id, name))
    return tuple(links)


async def _saved_workflow_links(
    db: AsyncSession,
    user_id: uuid.UUID,
    workflow_ids: tuple[str, ...],
    public_base_url: str,
) -> tuple[WorkflowLink, ...]:
    """Editor links for the workflows a turn saved, limited to ones the user can open."""
    links: list[WorkflowLink] = []
    for raw_id in workflow_ids:
        try:
            workflow_id = uuid.UUID(raw_id)
        except ValueError:
            continue
        workflow = await get_workflow_for_user(db, workflow_id, user_id)
        if workflow is not None:
            links.append(workflow_link(public_base_url, workflow.id, workflow.name))
    return tuple(links)


async def _conversation_response(
    db: AsyncSession, user_id: uuid.UUID, conversation: DashboardConversation
) -> ConversationResponse:
    result = ConversationResponse.model_validate(conversation)
    if result.board_id and not await reachable_board_ids(db, {result.board_id}, user_id):
        result.board_id = None
    return result


@router.get("", response_model=ConversationListResponse)
async def list_conversations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    q: Annotated[str | None, Query(max_length=SEARCH_QUERY_MAX_CHARS)] = None,
) -> ConversationListResponse:
    """List the current user's conversations, pinned first then newest.

    With `q`, only those whose title or the visible text of a message contains it; a
    conversation found by a message carries a snippet of it.
    """
    query = (
        select(DashboardConversation)
        .where(DashboardConversation.user_id == current_user.id)
        # Never list a Heym node's chat without history, nor a Space's shared conversation.
        .where(
            DashboardConversation.source.notin_(
                [TEMPORARY_CONVERSATION_SOURCE, SPACE_CONVERSATION_SOURCE]
            )
        )
        .order_by(
            DashboardConversation.is_pinned.desc(),
            DashboardConversation.updated_at.desc(),
        )
    )
    search = normalized_query(q)
    if search is not None:
        query = with_search(query, search)
    conversations = (await db.execute(query)).scalars().all()
    items = [ConversationResponse.model_validate(c) for c in conversations]
    boards = await reachable_board_ids(
        db, {c.board_id for c in items if c.board_id}, current_user.id
    )
    for item in items:
        if item.board_id not in boards:
            item.board_id = None
    if search is not None:
        by_message = [item.id for item in items if not title_matches(item.title, search)]
        snippets = await match_snippets(db, by_message, search)
        items = [item.model_copy(update={"match_snippet": snippets.get(item.id)}) for item in items]
    return ConversationListResponse(conversations=items)


@router.post("", response_model=ConversationResponse, status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    token_client: str | None = Depends(get_token_client),
) -> ConversationResponse:
    """Create a conversation; a Space's is shared with a team its creator belongs to.

    One created with Heym Work's token is marked as Work's; the body cannot claim it.
    """
    shared = body.source == SPACE_CONVERSATION_SOURCE
    if body.board_id and (
        shared or not await reachable_board_ids(db, {body.board_id}, current_user.id)
    ):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Board not found")
    if not shared and (body.team_id is not None or body.instructions is not None):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="team_id and instructions need source space",
        )
    if shared:
        if body.team_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="team_id is required"
            )
        await _require_team_member(db, body.team_id, current_user.id)
    conversation = DashboardConversation(
        user_id=current_user.id,
        title=body.title or DEFAULT_CONVERSATION_TITLE,
        source=body.source,
        board_id=body.board_id,
        client=WORK_CONVERSATION_CLIENT if token_client == WORK_CLIENT else None,
        team_id=body.team_id,
        instructions=(body.instructions or "").strip() or None,
    )
    db.add(conversation)
    await db.commit()
    await db.refresh(conversation)
    return ConversationResponse.model_validate(conversation)


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def clear_conversations(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete the current user's conversations; a Space's shared ones stay with the Space.

    Running replies stop first, as when one conversation is deleted.
    """
    running = await db.execute(
        select(DashboardConversation.id).where(
            DashboardConversation.user_id == current_user.id,
            DashboardConversation.source != SPACE_CONVERSATION_SOURCE,
            DashboardConversation.is_running.is_(True),
        )
    )
    await _stop_turn_before_delete(*(str(running_id) for running_id in running.scalars().all()))
    await db.execute(
        delete(DashboardConversation).where(
            DashboardConversation.user_id == current_user.id,
            DashboardConversation.source != SPACE_CONVERSATION_SOURCE,
        )
    )
    await db.commit()
    await asyncio.to_thread(delete_all_chat_workspaces, current_user.id)


@router.post("/projects/rename", status_code=status.HTTP_204_NO_CONTENT)
async def rename_chat_project(
    body: ChatProjectRename,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Rename a personal chat project without changing conversation recency."""
    personal = (
        DashboardConversation.user_id == current_user.id,
        DashboardConversation.source.notin_(
            [TEMPORARY_CONVERSATION_SOURCE, SPACE_CONVERSATION_SOURCE]
        ),
    )
    if body.name != body.new_name and await db.scalar(
        select(DashboardConversation.id)
        .where(*personal, DashboardConversation.project == body.new_name)
        .limit(1)
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A chat project already has that name."
        )
    result = await db.execute(
        update(DashboardConversation)
        .where(*personal, DashboardConversation.project == body.name)
        .values(project=body.new_name, updated_at=DashboardConversation.updated_at)
    )
    if not result.rowcount:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Chat project not found.")
    await db.commit()


@router.get("/quick-prompts", response_model=QuickPromptsResponse)
async def get_quick_prompts(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QuickPromptsResponse:
    """Return the current user's quick prompts, or defaults if none saved."""
    result = await db.execute(
        select(DashboardChatQuickPrompts).where(
            DashboardChatQuickPrompts.user_id == current_user.id
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        return QuickPromptsResponse(prompts=DEFAULT_QUICK_PROMPTS)
    return QuickPromptsResponse(prompts=list(row.prompts))


@router.put("/quick-prompts", response_model=QuickPromptsResponse)
async def save_quick_prompts(
    body: QuickPromptsUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QuickPromptsResponse:
    """Replace the current user's quick prompts list (max 7 items)."""
    cleaned = [p.strip() for p in body.prompts if p.strip()]
    if len(cleaned) > MAX_QUICK_PROMPTS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Maximum {MAX_QUICK_PROMPTS} prompts allowed",
        )
    for p in cleaned:
        if len(p) > MAX_PROMPT_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Each prompt must be at most {MAX_PROMPT_LENGTH} characters",
            )

    result = await db.execute(
        select(DashboardChatQuickPrompts).where(
            DashboardChatQuickPrompts.user_id == current_user.id
        )
    )
    row = result.scalar_one_or_none()
    if row is None:
        db.add(DashboardChatQuickPrompts(user_id=current_user.id, prompts=cleaned))
    else:
        row.prompts = cleaned
    await db.commit()
    return QuickPromptsResponse(prompts=cleaned)


@router.post("/instructions/draft", response_model=InstructionsDraftResponse)
async def draft_conversation_instructions(
    body: InstructionsDraftRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> InstructionsDraftResponse | StreamingResponse:
    """Write instructions for a team conversation with a model the caller may use.

    Nothing is stored; the answer goes into the caller's form, and Traces keeps the call.
    With `Accept: text/event-stream` the answer is a heartbeat stream (`run_ai_operation`).
    """

    async def draft(session: AsyncSession, user: User) -> InstructionsDraftResponse:
        credential = await get_accessible_credential(session, body.credential_id, user.id)
        if credential is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found"
            )
        if credential.type not in LLM_CREDENTIAL_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
            )
        drafted = await draft_instructions(
            credential,
            user.id,
            body.model,
            draft_prompt(body.title, body.description, body.team_name, body.current),
            body.max_chars,
            str(body.session_id or uuid.uuid4()),
        )
        return InstructionsDraftResponse(
            instructions=drafted.instructions, trace_id=drafted.trace_id
        )

    return await run_ai_operation(request, db, current_user, draft)


@router.get("/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationDetailResponse:
    """Get a conversation with all its messages."""
    result = await db.execute(
        select(DashboardConversation)
        .where(
            DashboardConversation.id == conversation_id,
            conversation_access_clause(current_user.id),
        )
        .options(
            selectinload(DashboardConversation.messages),
            selectinload(DashboardConversation.queue_items),
        )
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    sorted_messages = sorted(conversation.messages, key=lambda m: m.created_at)
    sorted_queue = sorted(conversation.queue_items, key=lambda item: (item.created_at, item.id))
    message_responses = [MessageResponse.model_validate(m) for m in sorted_messages]
    if sorted_messages and sorted_messages[-1].role == "assistant":
        latest = sorted_messages[-1]
        versions = await reply_versions(db, latest.id) if latest.version_count else []
        message_responses[-1] = _latest_reply_response(latest, versions)
    summary = await _conversation_response(db, current_user.id, conversation)
    return ConversationDetailResponse(
        **summary.model_dump(exclude={"match_snippet"}),
        last_credential_id=conversation.last_credential_id,
        last_model=conversation.last_model,
        messages=message_responses,
        queued_messages=[_queued_message_response(item) for item in sorted_queue],
        first_request=_first_request_response(conversation, sorted_messages),
    )


def _first_request_response(
    conversation: DashboardConversation, messages: list[DashboardMessage]
) -> FirstRequest | None:
    found = first_request_of(conversation, messages)
    return FirstRequest(text=found.text, kind=found.kind) if found is not None else None


@router.put("/{conversation_id}", response_model=ConversationResponse)
async def update_conversation(
    conversation_id: uuid.UUID,
    body: ConversationUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    """Rename, pin, move to a project, or change instructions or team.

    In a team conversation the members may change the title and instructions (a Space's name
    and settings); pinning and the team stay with the owner.
    """
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    if conversation.user_id != current_user.id and (
        body.is_pinned is not None or body.team_id is not None
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    moving = "project" in body.model_fields_set
    if moving:
        if (
            conversation.user_id != current_user.id
            or conversation.source == SPACE_CONVERSATION_SOURCE
        ):
            raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conversation not found")
        conversation.project = body.project
    if moving or body.is_pinned is not None:
        # Organizing history does not make an older chat the latest conversation.
        flag_modified(conversation, "updated_at")
    if body.title is not None:
        conversation.title = body.title
    if body.is_pinned is not None:
        conversation.is_pinned = body.is_pinned
    if body.instructions is not None:
        conversation.instructions = body.instructions.strip() or None
    if body.team_id is not None:
        if conversation.source != SPACE_CONVERSATION_SOURCE:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Only a Space conversation has a team",
            )
        await _require_team_member(db, body.team_id, current_user.id)
        conversation.team_id = body.team_id
    await db.commit()
    await db.refresh(conversation)
    return await _conversation_response(db, current_user.id, conversation)


@router.post(
    "/{conversation_id}/fork",
    response_model=ConversationForkResponse,
    status_code=status.HTTP_201_CREATED,
)
async def fork_conversation(
    conversation_id: uuid.UUID,
    body: ConversationFork,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationForkResponse:
    """Copy the conversation through one of its messages into a new conversation.

    The copy keeps the owner, team, source, title and instructions, so an edit of a user
    message can continue there with `edit_message_id`, or the conversation can go on from a
    reply, while the original stays as it was. Without a message the copy starts empty. It
    also keeps who forked it, who may delete it like its owner.
    """
    source = await _get_conversation_or_404(conversation_id, current_user.id, db)
    rows = (
        (
            await db.execute(
                select(DashboardMessage)
                .where(DashboardMessage.conversation_id == conversation_id)
                .order_by(DashboardMessage.created_at, DashboardMessage.id)
            )
        )
        .scalars()
        .all()
    )
    copied: Sequence[DashboardMessage] = []
    if body.through_message_id is not None:
        through = next(
            (index for index, row in enumerate(rows) if row.id == body.through_message_id), None
        )
        if through is None or rows[through].role not in FORK_POINT_ROLES:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=EDIT_NOT_FOUND)
        copied = rows[: through + 1]
    fork = DashboardConversation(
        id=uuid.uuid4(),
        user_id=source.user_id,
        started_by_user_id=current_user.id,
        title=source.title,
        source=source.source,
        team_id=source.team_id,
        instructions=source.instructions,
        last_credential_id=source.last_credential_id,
        last_model=source.last_model,
    )
    db.add(fork)
    await db.flush()
    edited_copy_id = uuid.uuid4() if copied else None
    for row in copied:
        db.add(
            DashboardMessage(
                id=edited_copy_id if row.id == body.through_message_id else uuid.uuid4(),
                conversation_id=fork.id,
                role=row.role,
                content=row.content,
                created_at=row.created_at,
                tool_calls=row.tool_calls,
                author_user_id=row.author_user_id,
            )
        )
    await db.commit()
    await db.refresh(fork)
    return ConversationForkResponse(
        conversation=ConversationResponse.model_validate(fork), edited_message_id=edited_copy_id
    )


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a conversation, its messages and the chat workspace of everyone who wrote in it.

    Its owner may, and so may the person who forked it while they can still open it.

    A running reply stops first, with the workflow test run it started. Workflows, eval
    suites, pages and Drive files it saved stay, and so does run history.
    """
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_delete=True
    )
    await _stop_turn_before_delete(str(conversation_id))
    authors = await db.execute(
        select(DashboardMessage.author_user_id)
        .where(
            DashboardMessage.conversation_id == conversation_id,
            DashboardMessage.author_user_id.is_not(None),
        )
        .distinct()
    )
    workspace_owners = {current_user.id, *authors.scalars()}
    await db.delete(conversation)
    await db.commit()
    for owner_id in workspace_owners:
        await asyncio.to_thread(delete_chat_workspace, owner_id, conversation_id)


@router.post("/{conversation_id}/title", response_model=ConversationResponse)
async def generate_conversation_title(
    conversation_id: uuid.UUID,
    body: ConversationTitleGenerate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationResponse:
    """Generate a deterministic title for a new conversation."""
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    if conversation.title != DEFAULT_CONVERSATION_TITLE:
        return await _conversation_response(db, current_user.id, conversation)

    msg_result = await db.execute(
        select(DashboardMessage)
        .where(DashboardMessage.conversation_id == conversation_id)
        .order_by(DashboardMessage.created_at)
    )
    messages = msg_result.scalars().all()
    user_message = next((m for m in messages if m.role == "user" and m.content.strip()), None)
    if user_message is None:
        return await _conversation_response(db, current_user.id, conversation)
    title = fallback_title(user_message.content)
    if title != DEFAULT_CONVERSATION_TITLE and conversation.title == DEFAULT_CONVERSATION_TITLE:
        conversation.title = title
        await db.commit()
        await db.refresh(conversation)

    return await _conversation_response(db, current_user.id, conversation)


@router.post("/{conversation_id}/summary", response_model=ProgressSummaryResponse)
async def summarize_conversation(
    conversation_id: uuid.UUID,
    body: ProgressSummaryRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ProgressSummaryResponse | StreamingResponse:
    """Write or update the Markdown record of what the conversation did and still has to do.

    Nothing is stored: Heym Work keeps the document, and people edit it there. A request with
    `after` and nothing said since answers 409. With `Accept: text/event-stream` the answer is
    a heartbeat stream (`run_ai_operation`).
    """

    async def summarize(session: AsyncSession, user: User) -> ProgressSummaryResponse:
        await _get_conversation_or_404(conversation_id, user.id, session)
        credential = await _chat_credential(session, str(body.credential_id), user.id)
        messages = messages_after(await _ordered_messages(session, conversation_id), body.after)
        if not messages:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=NOTHING_TO_SUMMARIZE)
        author_ids = {message.author_user_id for message in messages if message.author_user_id}
        named = await session.execute(
            select(User.id, User.name, User.email).where(User.id.in_(author_ids))
        )
        names = {row.id: row.name or row.email for row in named}
        prompt = summary_prompt(messages, names, body.current)
        covered_until = messages[-1].created_at
        # Nothing to write: give the connection back while the model answers.
        await session.commit()
        written = await write_progress_summary(
            credential, user.id, body.model, prompt, str(conversation_id)
        )
        return ProgressSummaryResponse(
            markdown=written.markdown,
            covered_until=covered_until,
            messages=len(messages),
            trace_id=written.trace_id,
        )

    return await run_ai_operation(request, db, current_user, summarize)


@router.post("/{conversation_id}/cancel", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_conversation_stream(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Stop the running reply. A solo queue is cleared; a team's is kept and paused."""
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_update=True
    )
    found = request_chat_cancel(str(conversation_id))
    event = await _stop_queue(db, conversation)
    if conversation.is_running:
        conversation.is_running = False
    row = await chat_turns.lock_turn(db, conversation_id)
    # Its process is gone and none has taken over yet, so nobody else saves and ends the reply.
    if not found and row is not None and chat_turns.is_silent(row):
        await _finish_unfinished_turn(db, row, await _recorded_reply(row), stop_event=event)
        return
    # Otherwise the row stays: the process that runs the turn ends it, or `continue_turn` does
    # when that process turns out to be gone.
    if row is not None and found:
        await db.delete(row)
    await db.commit()
    await registry.publish(str(conversation_id), {"type": event})


async def _resolve_build_request(
    db: AsyncSession, user_id: uuid.UUID, body: MessageCreate | ReplyRegenerate
) -> BuildRequest | None:
    """The turn's build mode, after checking that an AI edit target is writable."""
    skill_only = body.allow_skill_write and not body.allow_build
    if body.target_workflow_id is not None and not body.allow_build and not body.allow_skill_write:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="target_workflow_id needs allow_build or allow_skill_write",
        )
    if not body.allow_build and not body.allow_skill_write:
        return None
    if body.target_workflow_id is not None:
        workflow = await get_workflow_for_user(db, body.target_workflow_id, user_id)
        if workflow is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
        if not await user_can_write_workflow(db, workflow, user_id):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You have read-only access to this workflow",
            )
    return BuildRequest(target_workflow_id=body.target_workflow_id, skill_only=skill_only)


async def _attachments_data(
    db: AsyncSession, user_id: uuid.UUID, body: MessageCreate
) -> list[dict]:
    """The attachments as stored; each Drive file is checked and described from its row."""
    requested = body.requested_attachments()
    if len(requested) > MAX_CHAT_ATTACHMENTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Attach at most {MAX_CHAT_ATTACHMENTS} files to one message",
        )
    stored: list[dict] = []
    for attachment in requested:
        if attachment.kind != "file":
            stored.append(attachment.model_dump(mode="json"))
            continue
        if attachment.file_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="file_id is required"
            )
        data = await _drive_attachment_data(db, user_id, attachment.file_id)
        if data is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        stored.append(data)
    return stored


async def _edited_turn_input(
    db: AsyncSession,
    user_id: uuid.UUID,
    content: str,
    original_content: str,
    attachments: list[dict],
) -> tuple[str, list[dict]]:
    """The edited turn's content and attachments, keeping the original's attachments.

    New attachments replace the old ones. A Drive file the user can no longer open keeps its
    stored reference as text, as it stood in the conversation; so do inline files.
    """
    if attachments:
        return content, attachments
    kept: list[dict] = []
    for carried in carried_attachments(original_content):
        if carried.drive_file_id is not None:
            data = await _drive_attachment_data(db, user_id, carried.drive_file_id)
            if data is not None:
                kept.append(data)
                continue
        content += carried.text_tail
    return content, kept


async def _drive_attachment_data(
    db: AsyncSession, user_id: uuid.UUID, file_id: uuid.UUID
) -> dict | None:
    """A Drive file the user can open, described from its row; None when they cannot."""
    access = await get_accessible_file(db, file_id, user_id)
    if access is None:
        return None
    row = access.file
    return {
        "name": row.filename,
        "kind": "file",
        "content": "",
        "file_id": str(row.id),
        "size": row.size_bytes,
        "mime": row.mime_type,
    }


@router.post(
    "/{conversation_id}/messages",
    response_model=SendMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def send_message(
    http_request: Request,
    conversation_id: uuid.UUID,
    body: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SendMessageResponse:
    """Accept a user message, launch a worker or persist it in the queue."""
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_update=True
    )

    msg_result = await db.execute(
        select(DashboardMessage)
        .where(DashboardMessage.conversation_id == conversation_id)
        .order_by(DashboardMessage.created_at)
    )
    existing_messages = msg_result.scalars().all()

    credential = await get_accessible_credential(db, uuid.UUID(body.credential_id), current_user.id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    build = await _resolve_build_request(db, current_user.id, body)
    attachments_data = await _attachments_data(db, current_user.id, body)
    content = body.content
    if body.edit_message_id is not None:
        if conversation.is_running:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=EDIT_WHILE_RUNNING)
        dropped = messages_from_edit(existing_messages, body.edit_message_id)
        if dropped is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=EDIT_NOT_FOUND)
        content, attachments_data = await _edited_turn_input(
            db, current_user.id, content, dropped[0].content, attachments_data
        )
        # The conversation rewinds to the point before the edited message.
        await db.execute(
            delete(DashboardMessage).where(
                DashboardMessage.conversation_id == conversation_id,
                DashboardMessage.id.in_([message.id for message in dropped]),
            )
        )
        existing_messages = existing_messages[: len(existing_messages) - len(dropped)]
    conv_id_str = str(conversation_id)
    if conversation.is_running:
        queued_at = datetime.now(timezone.utc)
        queue_item = DashboardChatQueueItem(
            id=uuid.uuid4(),
            conversation_id=conversation_id,
            content=body.content,
            credential_id=credential.id,
            model=body.model,
            attachment=attachments_data or None,
            allow_build=build is not None and not build.skill_only,
            allow_skill_write=build is not None and build.skill_only,
            build_target_workflow_id=build.target_workflow_id if build is not None else None,
            browser_approval=body.browser_approval,
            browser_input=body.browser_input,
            browser_offer=body.browser_offer,
            author_user_id=current_user.id,
            created_at=queued_at,
            updated_at=queued_at,
        )
        db.add(queue_item)
        conversation.has_unread = False
        conversation.last_credential_id = credential.id
        conversation.last_model = body.model
        await db.commit()
        await db.refresh(queue_item)
        queued_response = _queued_message_response(queue_item)
        conv_result = await db.execute(
            select(DashboardConversation)
            .where(
                DashboardConversation.id == conversation_id,
                conversation_access_clause(current_user.id),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        locked_conv = conv_result.scalar_one_or_none()
        if locked_conv is not None and not locked_conv.is_running:
            locked_conv.is_running = True
            public_base_url = build_public_base_url(http_request)
            await _begin_queue(db, conversation_id, current_user.id, public_base_url)
            await db.commit()
            await registry.create_task(conv_id_str)
            task = asyncio.create_task(
                _process_chat_queue(
                    conv_id=conv_id_str,
                    user_id=current_user.id,
                    public_base_url=public_base_url,
                )
            )
            _chat_tasks[conv_id_str] = task
        else:
            await db.commit()
            await registry.publish(
                conv_id_str,
                {
                    "type": "queued_message_created",
                    "queued_message": queued_response.model_dump(mode="json"),
                },
            )
        return SendMessageResponse(
            conversation_id=conversation_id,
            status="queued",
            queued_message=queued_response,
        )

    user_message = _build_user_message(
        content, [FileAttachment.model_validate(data) for data in attachments_data]
    )
    message_created_at = datetime.now(timezone.utc)
    message = DashboardMessage(
        id=uuid.uuid4(),
        conversation_id=conversation_id,
        role="user",
        content=user_message["content"],
        created_at=message_created_at,
        author_user_id=current_user.id,
    )
    db.add(message)
    conversation.is_running = True
    conversation.has_unread = False
    conversation.queue_paused_by_message_id = None
    conversation.last_credential_id = credential.id
    conversation.last_model = body.model
    # Name a new chat before the model runs, so the list shows the title while it answers.
    named_now = len(existing_messages) == 0 and conversation.title == DEFAULT_CONVERSATION_TITLE
    if named_now:
        conversation.title = fallback_title(content)
        named_now = conversation.title != DEFAULT_CONVERSATION_TITLE
    provisional_title = conversation.title
    public_base_url = build_public_base_url(http_request)
    turn = await _with_turn_row(
        db,
        ChatTurn(
            content=content,
            credential_id=credential.id,
            model=body.model,
            attachments=attachments_data,
            build=build,
            browser_approval=body.browser_approval,
            browser_input=body.browser_input,
            browser_offer=body.browser_offer,
            reply_id=uuid.uuid4(),
        ),
        conversation_id,
        current_user.id,
        public_base_url,
    )
    await db.commit()
    await db.refresh(message)

    await registry.create_task(conv_id_str)
    if named_now:
        # After create_task, which starts this turn's stream afresh.
        await registry.publish(conv_id_str, {"type": "title", "title": provisional_title})
        _start_intent_title(
            conv_id_str, current_user.id, credential.id, body.model, content, provisional_title
        )

    task = asyncio.create_task(
        _process_chat(
            conv_id=conv_id_str,
            user_id=current_user.id,
            content=content,
            credential_id=credential.id,
            model=body.model,
            attachments=attachments_data,
            public_base_url=public_base_url,
            build=build,
            browser_approval=body.browser_approval,
            browser_input=body.browser_input,
            browser_offer=body.browser_offer,
            turn_id=turn.turn_id,
            reply_id=turn.reply_id,
        )
    )
    _chat_tasks[conv_id_str] = task

    return SendMessageResponse(
        conversation_id=conversation_id,
        status="started",
        user_message=_message_response(message),
    )


async def _ordered_messages(db: AsyncSession, conversation_id: uuid.UUID) -> list[DashboardMessage]:
    result = await db.execute(
        select(DashboardMessage)
        .where(DashboardMessage.conversation_id == conversation_id)
        .order_by(DashboardMessage.created_at, DashboardMessage.id)
    )
    return list(result.scalars().all())


async def _chat_credential(db: AsyncSession, credential_id: str, user_id: uuid.UUID) -> Any:
    """An LLM credential the user can use, or the error send_message answers with."""
    credential = await get_accessible_credential(db, uuid.UUID(credential_id), user_id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )
    return credential


async def _request_drive_files(
    db: AsyncSession, user_id: uuid.UUID, request_content: str
) -> list[dict]:
    """The Drive files a stored request carried, checked again; inline files stay its text."""
    files: list[dict] = []
    for carried in carried_attachments(request_content):
        if carried.drive_file_id is None:
            continue
        data = await _drive_attachment_data(db, user_id, carried.drive_file_id)
        if data is not None:
            files.append(data)
    return files


def _latest_reply_response(
    reply: DashboardMessage, versions: list[DashboardMessageVersion]
) -> MessageResponse:
    """The latest reply with the actions its versions took, which Regenerate never repeats."""
    actions = taken_actions([reply.tool_calls, *(version.tool_calls for version in versions)])
    return MessageResponse.model_validate(reply).model_copy(update={"taken_actions": actions})


@router.post(
    "/{conversation_id}/messages/{message_id}/regenerate",
    response_model=ReplyRegenerateResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def regenerate_reply(
    http_request: Request,
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: ReplyRegenerate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ReplyRegenerateResponse:
    """Answer the latest message again; the earlier answer stays as a version of the reply.

    Only the latest reply can be regenerated, and not while a reply runs. When a version of
    the reply took actions (ran or saved a workflow, changed a board), the new answer gets
    read-only tools only, so nothing it did happens twice. The stream carries the new answer
    under the reply's id.
    """
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_update=True
    )
    if conversation.is_running:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=REGENERATE_WHILE_RUNNING)
    found = regenerable_reply(await _ordered_messages(db, conversation_id), message_id)
    if isinstance(found, str):
        code = status.HTTP_404_NOT_FOUND if found == REPLY_NOT_FOUND else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=found)
    reply, request = found
    credential = await _chat_credential(db, body.credential_id, current_user.id)
    build = await _resolve_build_request(db, current_user.id, body)
    drive_files = await _request_drive_files(db, current_user.id, request.content)
    keep_shown_version(db, reply)
    conversation.is_running = True
    conversation.has_unread = False
    conversation.queue_paused_by_message_id = None
    conversation.last_credential_id = credential.id
    conversation.last_model = body.model
    public_base_url = build_public_base_url(http_request)
    turn = await _with_turn_row(
        db,
        ChatTurn(
            content=split_attachment_block(request.content)[0],
            credential_id=credential.id,
            model=body.model,
            attachments=drive_files,
            build=build,
            regenerate_of=reply.id,
            browser_approval=body.browser_approval,
            browser_input=body.browser_input,
            browser_offer=body.browser_offer,
        ),
        conversation_id,
        current_user.id,
        public_base_url,
    )
    await db.commit()

    conv_id_str = str(conversation_id)
    await registry.create_task(conv_id_str)
    task = asyncio.create_task(
        _process_chat(
            conv_id=conv_id_str,
            user_id=current_user.id,
            content=turn.content,
            credential_id=credential.id,
            model=body.model,
            attachments=drive_files,
            public_base_url=public_base_url,
            build=build,
            regenerate_of=reply.id,
            browser_approval=body.browser_approval,
            browser_input=body.browser_input,
            browser_offer=body.browser_offer,
            turn_id=turn.turn_id,
        )
    )
    _chat_tasks[conv_id_str] = task
    return ReplyRegenerateResponse(
        conversation_id=conversation_id, message_id=reply.id, status="started"
    )


@router.put(
    "/{conversation_id}/messages/{message_id}/version",
    response_model=MessageResponse,
)
async def select_reply_version(
    conversation_id: uuid.UUID,
    message_id: uuid.UUID,
    body: ReplyVersionSelect,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageResponse:
    """Show another version of the latest reply; the next message continues from it."""
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_update=True
    )
    if conversation.is_running:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SWITCH_WHILE_RUNNING)
    messages = await _ordered_messages(db, conversation_id)
    reply = next((m for m in messages if m.id == message_id and m.role == "assistant"), None)
    if reply is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=REPLY_NOT_FOUND)
    if messages[-1].id != reply.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=SWITCH_NOT_LATEST)
    versions = await reply_versions(db, reply.id)
    chosen = next((version for version in versions if version.position == body.version), None)
    if chosen is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=VERSION_NOT_FOUND)
    show_version(reply, chosen)
    response = _latest_reply_response(reply, versions)
    await db.commit()
    return response


@router.post("/{conversation_id}/suggestion", response_model=NextPromptResponse)
async def suggest_next_prompt(
    conversation_id: uuid.UUID,
    body: NextPromptRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> NextPromptResponse:
    """The message the user is likely to send next, for the composer to offer as grey text.

    Empty while a reply runs, after a questions card, or when the model sees no likely
    follow-up. Each reply is asked once: the answer is kept on it, and a request while a
    finished turn is still asking waits for that answer. Nothing is sent: the user takes the
    suggestion with Tab and sends it.
    """
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    if conversation.is_running:
        return NextPromptResponse()
    messages = await _ordered_messages(db, conversation_id)
    last = messages[-1] if messages else None
    if last is None or last.role != "assistant":
        return NextPromptResponse()
    if last.next_prompt is not None:
        return NextPromptResponse(suggestion=last.next_prompt or None, message_id=last.id)
    if suggestion_context(messages) is None:
        return NextPromptResponse()
    credential = await _chat_credential(db, body.credential_id, current_user.id)
    # Nothing to write: give the connection back while the model answers.
    await db.commit()
    # Shielded: a client that leaves does not cancel an answer other readers wait for.
    suggestion = await asyncio.shield(
        _start_next_prompt(
            str(conversation_id), last.id, current_user.id, credential.id, body.model
        )
    )
    return NextPromptResponse(suggestion=suggestion, message_id=last.id)


async def _get_queue_item_or_404(
    conversation_id: uuid.UUID,
    item_id: uuid.UUID,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> DashboardChatQueueItem:
    result = await db.execute(
        select(DashboardChatQueueItem)
        .join(
            DashboardConversation,
            DashboardChatQueueItem.conversation_id == DashboardConversation.id,
        )
        .where(
            DashboardChatQueueItem.id == item_id,
            DashboardChatQueueItem.conversation_id == conversation_id,
            conversation_access_clause(user_id),
        )
    )
    item = result.scalar_one_or_none()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Queued message not found"
        )
    return item


@router.patch(
    "/{conversation_id}/queue/{item_id}",
    response_model=QueuedMessageResponse,
)
async def update_queued_message(
    conversation_id: uuid.UUID,
    item_id: uuid.UUID,
    body: QueuedMessageUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> QueuedMessageResponse:
    """Update a queued message before it starts running."""
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    item = await _get_queue_item_or_404(conversation_id, item_id, current_user.id, db)
    if item.author_user_id is not None and item.author_user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the person who sent this message can change it",
        )
    cleaned = body.content.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Queued message content cannot be empty",
        )
    item.content = cleaned
    await db.commit()
    await db.refresh(item)
    response = _queued_message_response(item)
    if conversation.is_running:
        await registry.publish(
            str(conversation_id),
            {
                "type": "queued_message_updated",
                "queued_message": response.model_dump(mode="json"),
            },
        )
    return response


@router.post(
    "/{conversation_id}/queue/{item_id}/send-now",
    response_model=SendMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def send_queued_message_now(
    http_request: Request,
    conversation_id: uuid.UUID,
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> SendMessageResponse:
    """Interrupt the current reply and append this queued message as the next turn.

    Keep the remaining queue, the item's attachments and its saved model/build settings.
    The existing stream publishes the partial reply before the selected user message.
    """
    conversation = await _get_conversation_or_404(
        conversation_id, current_user.id, db, for_update=True
    )
    item = await _get_queue_item_or_404(conversation_id, item_id, current_user.id, db)
    conv_id = str(conversation_id)
    previous = _chat_tasks.get(conv_id)
    if previous is not None and previous.done():
        previous = None
    if previous in _queue_interrupt_tasks or (conversation.is_running and previous is None):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="The current response cannot be interrupted yet. Please try again shortly.",
        )
    response = _queued_message_response(item)
    conversation.is_running = True
    conversation.has_unread = False
    conversation.queue_paused_by_message_id = None
    public_base_url = build_public_base_url(http_request)
    await _begin_queue(db, conversation_id, current_user.id, public_base_url)

    def launch_worker() -> None:
        task = asyncio.create_task(
            _process_chat_queue(
                conv_id=conv_id,
                user_id=current_user.id,
                public_base_url=public_base_url,
                first_item_id=item_id,
                interrupted_task=previous,
            )
        )
        _chat_tasks[conv_id] = task
        _queue_interrupt_tasks.add(task)
        task.add_done_callback(_queue_interrupt_tasks.discard)

    if previous is not None:
        request_chat_cancel(conv_id)
        # Transfer ownership before releasing the row lock. The old worker persists its
        # partial reply without clearing the queue; the successor waits for that to finish.
        launch_worker()
        await db.commit()
    else:
        await db.commit()
        await registry.create_task(conv_id)
        launch_worker()

    return SendMessageResponse(
        conversation_id=conversation_id, status="started", queued_message=response
    )


@router.delete("/{conversation_id}/queue/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_queued_message(
    conversation_id: uuid.UUID,
    item_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Delete a queued message before it starts running."""
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    item = await _get_queue_item_or_404(conversation_id, item_id, current_user.id, db)
    await db.delete(item)
    await db.commit()
    if conversation.is_running:
        await registry.publish(
            str(conversation_id),
            {"type": "queued_message_deleted", "queued_message_id": str(item_id)},
        )


@router.get("/{conversation_id}/stream")
async def stream_conversation(
    conversation_id: uuid.UUID,
    user_id: uuid.UUID = Depends(get_current_user_id),
) -> StreamingResponse:
    """SSE endpoint: subscribe to in-progress or already-finished background task.

    Auth and the pre-stream check run in a short-lived session that is released before
    streaming starts, so a long-lived SSE response never pins a DB connection.
    """
    conv_id_str = str(conversation_id)
    async with async_session_maker() as db:
        conversation = await _get_conversation_or_404(conversation_id, user_id, db)
        if conversation.is_running and not await registry.has_task(conv_id_str):
            conversation.is_running = False
            await db.commit()

    async def event_generator() -> AsyncGenerator[str, None]:
        async with registry.subscribe(conv_id_str) as queue:
            if queue is None:
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return
            while True:
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=CHAT_STREAM_KEEPALIVE_SECONDS
                    )
                except TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    yield f"data: {json.dumps({'type': 'done'})}\n\n"
                    break
                if isinstance(item, str):
                    yield item
                else:
                    yield f"data: {json.dumps(item)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{conversation_id}/browser/{run_id}/frame")
async def browser_frame(
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """What a running `browse_web` shows now, for everyone who may open the conversation.

    The picture is gone once the run ends; the stream's `browser_frame` events say when there is a
    newer one.
    """
    await _get_conversation_or_404(conversation_id, current_user.id, db)
    picture = await asyncio.to_thread(read_frame, conversation_id, run_id)
    if picture is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No browser is running")
    return Response(
        content=picture,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.post("/{conversation_id}/browser/{run_id}/decision", status_code=status.HTTP_204_NO_CONTENT)
async def decide_browser_send(
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    body: BrowserDecisionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Approve, change or decline the form a running `browse_web` waits with, or fill in its fields.

    The browser goes on where it paused. What the user fills in goes into the page only. Only the
    user whose message started it can answer, and the first answer counts: a later one gets 409.
    """
    await _get_conversation_or_404(conversation_id, current_user.id, db)
    await asyncio.to_thread(decide_send, current_user, conversation_id, run_id, body)


@router.put(
    "/{conversation_id}/browser/{run_id}/auto-approve", status_code=status.HTTP_204_NO_CONTENT
)
async def switch_browser_auto_approve(
    conversation_id: uuid.UUID,
    run_id: uuid.UUID,
    body: BrowserAutoApproveRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Let a running `browse_web` send forms and press buttons without asking, or ask again.

    Turning it on also approves a form that waits now. It holds for this browser only, never for what
    only the user can enter, and only the user whose message started the browser can change it. The
    stream's `browser_auto_approve` events say where it is.
    """
    await _get_conversation_or_404(conversation_id, current_user.id, db)
    await asyncio.to_thread(switch_auto_approve, current_user, conversation_id, run_id, body)


@router.patch("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_conversation_read(
    conversation_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Clear the has_unread flag for a conversation."""
    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    conversation.has_unread = False
    await db.commit()


@router.get("/{conversation_id}/context-summary", response_model=ContextSummaryResponse)
async def get_context_summary(
    conversation_id: uuid.UUID,
    credential_id: uuid.UUID,
    model: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ContextSummaryResponse:
    """Compute the static (idle-state) context usage for a conversation."""
    from app.api.ai_assistant import _context_breakdown
    from app.services.context_compressor import get_context_limit

    conversation = await _get_conversation_or_404(conversation_id, current_user.id, db)
    msg_result = await db.execute(
        select(DashboardMessage)
        .where(DashboardMessage.conversation_id == conversation.id)
        .order_by(DashboardMessage.created_at)
    )
    all_messages = msg_result.scalars().all()
    history = [{"role": m.role, "content": m.content} for m in all_messages]
    if len(history) > MAX_DASHBOARD_CHAT_HISTORY:
        history = history[-MAX_DASHBOARD_CHAT_HISTORY:]

    credential = await get_accessible_credential(db, credential_id, current_user.id)
    if credential is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Credential not found")
    config = decrypt_config(credential.encrypted_config)
    # A token-count estimate, not a model request, so it must not spend a decision
    # call; on Auto Model the fallback option stands in for the window size.
    client, _provider, model, _trace = resolve_model_binding(
        credential, config, model, consult_router=False
    )

    parts = await _assemble_system_prompt_parts(
        current_user,
        db,
        include_attachment_instructions=False,
        conversation_instructions=conversation.instructions or "",
    )
    breakdown = _context_breakdown(
        base_system_prompt=parts.base_system_prompt
        + parts.credentials_block
        + parts.knowledge_bases_block,
        workflows_block=parts.workflows_block,
        user_rules=parts.user_rules,
        history=history,
        attachment_content=None,
    )
    used = sum(breakdown.values())
    limit = await asyncio.to_thread(get_context_limit, model, client, current_user.id)
    return ContextSummaryResponse(used=used, limit=limit, breakdown=breakdown)
