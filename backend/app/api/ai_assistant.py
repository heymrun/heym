import asyncio
import contextlib
import copy
import json
import logging
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, replace
from datetime import datetime, timezone
from threading import Event, Thread
from typing import TYPE_CHECKING, Any, AsyncGenerator, Iterator, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from openai import OpenAI
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import (
    compute_analytics_breakdown,
    compute_analytics_stats,
    upsert_workflow_analytics_snapshot,
)
from app.api.chat_boards import (
    BOARD_TOOL_NAMES,
    BOARD_TOOL_SCHEMAS,
    board_tool_label,
    call_board_tool,
    summarize_board_tool,
)
from app.api.chat_dashboard_builds import (
    DASHBOARD_BUILD_TOOL_NAMES,
    DASHBOARD_BUILD_TOOL_SCHEMAS,
    WidgetModel,
    call_dashboard_build_tool,
    dashboard_build_tool_label,
    summarize_dashboard_build_tool,
)
from app.api.chat_dashboards import (
    DASHBOARD_TOOL_NAMES,
    DASHBOARD_TOOL_SCHEMAS,
    call_dashboard_tool,
    dashboard_change_events,
    dashboard_tool_label,
    summarize_dashboard_tool,
)
from app.api.chat_data_tables import (
    DATA_TABLE_TOOL_NAMES,
    DATA_TABLE_TOOL_SCHEMAS,
    call_data_table_tool,
    data_table_tool_label,
    summarize_data_table_tool,
)
from app.api.chat_files import AssistantFileTools, ChatFileTools
from app.api.chat_folders import (
    FOLDER_TOOL_NAMES,
    FOLDER_TOOL_SCHEMAS,
    call_folder_tool,
    folder_tool_label,
    summarize_folder_tool,
)
from app.api.chat_knowledge_bases import (
    KNOWLEDGE_BASE_PROMPT,
    KNOWLEDGE_BASE_TOOL_NAMES,
    KNOWLEDGE_BASE_TOOL_SCHEMAS,
    call_knowledge_base_tool,
    knowledge_base_clarification_prompt,
    knowledge_base_tool_label,
    knowledge_bases_prompt_block,
    summarize_knowledge_base_tool,
)
from app.api.chat_llm_usage import (
    LLM_USAGE_TOOL_SCHEMA,
    call_llm_usage_tool,
    summarize_llm_usage,
)
from app.api.chat_llm_usage import TOOL_LABEL as LLM_USAGE_TOOL_LABEL
from app.api.chat_llm_usage import TOOL_NAME as LLM_USAGE_TOOL_NAME
from app.api.chat_memory import (
    USER_MEMORY_PROMPT,
    USER_MEMORY_TOOL_NAMES,
    USER_MEMORY_TOOL_SCHEMAS,
    call_user_memory_tool,
    summarize_user_memory_tool,
    user_memory_tool_label,
)
from app.api.chat_team_share import report_workflow_share, share_new_workflow
from app.api.chat_work import ChatWorkTools
from app.api.data_tables import create_data_table as create_data_table_route
from app.api.deps import get_current_user
from app.api.schedules import fetch_schedule_events_for_user
from app.api.workflows import (
    _finalize_allow_downstream_history,
    _persist_global_variables_from_execution,
    _spawn_detached_task,
    collect_referenced_workflows,
    count_encrypted_recent_executions_for_user,
    extract_input_fields_from_workflow,
    extract_output_node_from_workflow,
    get_credentials_context,
    get_recent_executions_for_user,
    get_workflow_for_user,
)
from app.db.models import (
    LLM_CREDENTIAL_TYPES,
    CodexFollowupRequest,
    Credential,
    CredentialType,
    ExecutionHistory,
    GlobalVariable,
    HITLRequest,
    Team,
    TeamMember,
    User,
    Workflow,
    WorkflowTeamShare,
)
from app.db.session import get_db
from app.models.schemas import DataTableColumnDef, DataTableCreate
from app.services import file_intake_service, template_service
from app.services.active_execution_overview import build_active_execution_overview
from app.services.agent_tool_observability import summarize_tool_calls
from app.services.assistant_node_edit import NODE_EDIT_TRACE_NODE_LABEL, build_node_edit_prompt
from app.services.assistant_yolo import (
    YOLO_TRACE_NODE_LABEL,
    YOLO_TRIGGER_SOURCE,
    YoloToolOutcome,
    stream_until_disconnect,
    stream_yolo_assistant_turn,
)
from app.services.background_tasks import spawn_background_task
from app.services.chat_attachments import MAX_CHAT_ATTACHMENTS, run_attachment
from app.services.chat_image_input import IMAGE_FIELD_KEYWORDS, image_input, is_image
from app.services.chat_progress import ToolProgress, follow_tool, workflow_draft_message
from app.services.chat_reply_versions import NOT_RUN_AGAIN, EarlierReply
from app.services.chat_round_stream import (
    RoundAnswer,
    RoundDraft,
    RoundProgress,
    complete_round,
    stream_round,
)
from app.services.chat_round_stream import is_context_overflow_error as _is_context_overflow_error
from app.services.chat_turns import TurnJournal
from app.services.codex_followup_service import get_codex_followup_by_token
from app.services.credential_access import (
    get_accessible_credential,
    load_accessible_credential_ids,
)
from app.services.credential_catalog import (
    CredentialPromptMode,
    build_credentials_prompt,
    format_credentials_prompt,
    load_credential_catalog,
)
from app.services.data_table_catalog import (
    COLUMN_TYPES,
    CatalogDataTable,
    DataTablePromptMode,
    build_data_tables_prompt,
    catalog_columns,
    format_data_tables_prompt,
    list_data_tables_payload,
    load_data_table_catalog,
    table_summary,
)
from app.services.doc_index import read_node_doc
from app.services.drive_file_access import get_accessible_file
from app.services.encryption import decrypt_config
from app.services.execution_cancellation import watch_execution_nodes
from app.services.file_sandbox.scope import RunFileScope
from app.services.generated_credentials import (
    CredentialChoice,
    CredentialPassResult,
    apply_generated_credentials,
    credentials_to_assign_payload,
    format_credential_choices,
    parse_credential_choices,
    requires_credentials_payload,
)
from app.services.generated_data_tables import (
    DataTableChoice,
    DataTablePassResult,
    apply_generated_data_tables,
    data_table_warnings_payload,
    format_data_table_choices,
    parse_data_table_choices,
    requires_data_table_payload,
)
from app.services.generated_node_match import previous_node_version
from app.services.global_variables_service import get_global_variables_context
from app.services.google_endpoint import llm_base_url
from app.services.hitl_service import (
    build_public_base_url,
    ensure_hitl_request_is_actionable,
    get_hitl_request_by_token,
    refresh_hitl_request_after_lost_claim,
    resume_hitl_request_in_background,
)
from app.services.llm_chat_bridge import completion_caller, gateway_protocol, skip_compression
from app.services.llm_provider import is_reasoning_model
from app.services.llm_trace import LLMTraceContext, record_llm_trace
from app.services.llm_transport import (
    MAX_TRUNCATED_TOOL_TURNS,
    TRUNCATED_TOOL_CALL_ERROR,
    is_truncated_turn,
    parse_tool_arguments,
    rejects_disable_reasoning,
)
from app.services.mcp_progress import running_node_message
from app.services.model_router import (
    RouteDecision,
    build_router_for_credential,
    load_option_credential,
)
from app.services.node_analytics_rollup import pending_on_first_write
from app.services.one_time_run_record import TEMPORARY_WORKFLOW_KIND
from app.services.openai_client import (
    create_google_client,
    create_guarded_openai_client,
    create_openai_client,
)
from app.services.pending_execution import persist_pending_execution
from app.services.review_deciders import ensure_may_decide
from app.services.review_decisions import (
    IN_CHAT,
    DecidedBy,
    DecidedIn,
    decision_from_heym,
    store_decision,
)
from app.services.run_history import record_run_history
from app.services.schedule_range import resolve_schedule_tool_range
from app.services.ssrf_guard import SsrfBlockedError
from app.services.timezone_utils import get_configured_timezone
from app.services.widget_record_data import (
    keep_stored_record_data,
    without_record_data,
    workflow_without_record_data,
)
from app.services.workflow_access import explicit_workflow_share_ids, user_can_write_workflow
from app.services.workflow_dsl_prompt import (
    CLARIFY_PROTOCOL_PROMPT,
    DASHBOARD_WIDGET_PROMPT_HINT,
    YOLO_PROTOCOL_PROMPT,
    build_assistant_prompt,
    is_dashboard_widget_workflow,
)
from app.services.workflow_edit_history_tool import (
    TOOL_DEFINITION as EDIT_HISTORY_TOOL_DEFINITION,
)
from app.services.workflow_edit_history_tool import (
    TOOL_NAME as EDIT_HISTORY_TOOL_NAME,
)
from app.services.workflow_edit_history_tool import (
    get_workflow_edit_history,
    summarize_edit_history,
)
from app.services.workflow_executor import (
    WorkflowCancelledError,
    _to_json_compatible,
    execute_workflow,
)
from app.services.workflow_patch import (
    CHANGE_BLOCK_RULES,
    WorkflowPatchResult,
    apply_workflow_patch,
    canvas_patch_prompt,
    changes_in,
    with_checked_nodes,
    written_nodes,
)
from app.services.workflow_read import read_workflow
from app.services.workflow_run_history_tool import get_workflow_run_history
from app.services.workflow_save import WorkflowSnapshot, add_workflow_version

if TYPE_CHECKING:
    from app.api.chat_browser import ChatBrowserTools
    from app.api.chat_build import ChatBuildSession

router = APIRouter()
logger = logging.getLogger(__name__)


async def _await_chat_completions(
    client: OpenAI,
    cancel_event: Event | None,
    **kwargs: Any,
) -> Any | None:
    """Run a blocking OpenAI chat completion off the event loop; honour cancel_event."""
    if cancel_event is not None and cancel_event.is_set():
        return None
    response = await asyncio.to_thread(completion_caller(client, kwargs.get("model", "")), **kwargs)
    if cancel_event is not None and cancel_event.is_set():
        return None
    return response


CANVAS_ASK_SYSTEM_PROMPT = """You are a helpful AI assistant integrated into the Heym workflow editor canvas. \
You can see the user's current workflow (nodes and edges) when provided, and you answer questions about it conversationally.

You can help with:
- Explaining what nodes do and how the workflow is structured
- Answering questions about Heym features, node types, expressions, and best practices
- Suggesting improvements or alternatives without modifying the canvas
- Debugging logic or helping understand execution flow

Do NOT generate workflow JSON or DSL output. Respond in plain language only.
Respond in the same language the user uses."""

CANVAS_ASK_SYSTEM_PROMPT = CANVAS_ASK_SYSTEM_PROMPT + CLARIFY_PROTOCOL_PROMPT


class FileAttachment(BaseModel):
    name: str
    kind: Literal["text", "image", "pdf", "zip", "file"]
    # Plain text for text/pdf, a base64 data URL for images and zips, empty for a Drive file.
    content: str = ""
    # kind "file": a Drive file the model opens with the file tools; never inlined.
    file_id: uuid.UUID | None = None
    size: int | None = None
    mime: str | None = None
    # kind "zip": the sender lets the zip's skills read the user's Drive files on an agent.
    skill_drive_files: bool = False

    def injection_value(self) -> str:
        """What a workflow input receives for this attachment: the Drive id or the content."""
        if self.kind == "file":
            return str(self.file_id or "")
        return self.content


def _readable_attachments(attachments: list[FileAttachment]) -> list[FileAttachment]:
    """The canvas assistant reads files: from Drive with its tools, or source text inline."""
    for attachment in attachments:
        if attachment.kind == "file" and attachment.file_id is None:
            raise ValueError("file_id is required")
        if attachment.kind not in ("file", "text"):
            raise ValueError("Attach a document, an image in Drive or a text file")
    return attachments


class AIAssistantRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    message: str
    current_workflow: dict | None = None
    conversation_history: list[dict] | None = None
    conversation_id: uuid.UUID | None = None
    available_workflows: list[dict] | None = None
    ask_mode: bool = False
    execution_log: dict | None = None
    yolo_mode: bool = False
    target_node_id: str | None = None
    target_node_doc: str | None = None
    # Files of this message; earlier messages carry theirs in their history entry.
    attachments: list[FileAttachment] = Field(default_factory=list, max_length=MAX_CHAT_ATTACHMENTS)

    @field_validator("attachments")
    @classmethod
    def _check_attachments(cls, value: list[FileAttachment]) -> list[FileAttachment]:
        return _readable_attachments(value)

    @field_validator("conversation_history")
    @classmethod
    def _check_history_attachments(cls, value: list[dict] | None) -> list[dict] | None:
        """Check the files of earlier messages the way the new message's are checked."""
        if value is None:
            return None
        return [
            {
                **entry,
                "attachments": _readable_attachments(
                    TypeAdapter(list[FileAttachment]).validate_python(entry["attachments"])
                ),
            }
            if "attachments" in entry
            else entry
            for entry in value
        ]

    @field_validator("current_workflow")
    @classmethod
    def _drop_record_data(cls, value: dict | None) -> dict | None:
        """The canvas's workflow reaches the model without per-record checklists."""
        return workflow_without_record_data(value)


class AnalyzeWorkflowRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    current_workflow: dict | None = None
    execution_log: dict | None = None

    @field_validator("current_workflow")
    @classmethod
    def _drop_record_data(cls, value: dict | None) -> dict | None:
        """The canvas's workflow reaches the model without per-record checklists."""
        return workflow_without_record_data(value)


class DashboardChatRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    message: str
    conversation_history: list[dict] | None = None
    conversation_id: uuid.UUID | None = None
    chat_surface: Literal["dashboard", "documentation"] | None = None
    user_rules: str | None = None
    client_local_datetime: str | None = None
    attachment: FileAttachment | None = None
    attachments: list[FileAttachment] = Field(default_factory=list, max_length=MAX_CHAT_ATTACHMENTS)

    def requested_attachments(self) -> list[FileAttachment]:
        """Every attached file in order: `attachment` first, then `attachments`."""
        single = [self.attachment] if self.attachment is not None else []
        return [*single, *self.attachments]


class FixTranscriptionRequest(BaseModel):
    credential_id: uuid.UUID
    model: str
    text: str


class FixTranscriptionResponse(BaseModel):
    fixed_text: str


WORKFLOW_ANALYZE_SYSTEM_PROMPT = """You analyze an automation workflow and produce a clear Markdown report.

Given the workflow's nodes and edges, write Markdown with these sections, in this exact order:

## Improvement areas
A bulleted list of concrete, actionable suggestions (reliability, error handling, missing validation, cost, clarity). Whenever the workflow handles credentials, user input, external requests, data exposure, injection-prone steps, or anything else security-relevant, include a clear **security** angle here (risks and how to mitigate them). Always cover these six checks explicitly:
1. **Error handling** — Inspect the provided `analysisContext`. ONLY when BOTH `hasErrorHandler` is false AND `errorWorkflowConfigured` is false (the workflow has no error handling at all), call this out and recommend adding an errorHandler node and/or configuring an error workflow ("on error, run workflow"). If at least one is present (`hasErrorHandler` true OR `errorWorkflowConfigured` true), the workflow already catches errors — do NOT mention error handling at all: no suggestion to add more, and no acknowledgement.
2. **Time saved** — ONLY when `minutesSavedPerRun` is null or zero, recommend setting an estimated "time saved per run" so the analytics time saved metric can populate. If it is already set, do NOT mention time saved at all (no acknowledgement).
3. **Network nodes** — For any node that performs network I/O (e.g. `httpRequest` and integration/API nodes such as slack, drive, notion, etc.), recommend node-specific error handling (enable retry and/or onError "continue on error") on those specific nodes by label.
4. **Alerts** — Inspect the provided `analysisContext`. ONLY when `hasAlertConfigured` is false (no alerts watch this workflow), recommend setting up alerts before going to prod — for example an error, duration, or cost alert. If alerts are already configured, do NOT mention alerts at all.
5. **Evals** — Inspect the provided `analysisContext`. When `agentNodes` is not empty and `hasAgentSuite` is false, recommend adding an **Agent Suite** in Evals for those agents (name them by label) to check which tools they must and must not call, and their latency, USD cost, tokens and tool calls against a baseline, or a **Prompt Suite** to test the agent's prompt across models. When `llmNodes` is not empty, recommend a **Prompt Suite** in Evals to test those LLM nodes' prompts (by label) across models. When both lists are empty, or the only agents already have an agent suite and there are no LLM nodes, do NOT mention evals.
6. **Run history encryption** — Inspect the provided `analysisContext`. ONLY when `runHistoryEncrypted` is false AND (the workflow appears to process personal data, such as names, emails, phone numbers, addresses, customer, patient, employee or payment details, form or chat submissions, OR `isShared` is true), suggest that the owner consider turning on **Encrypt run history** in the workflow settings, so the inputs, outputs and node results of production runs are stored encrypted and can only be viewed through an audited unlock. If `runHistoryEncrypted` is true, or neither condition holds, do NOT mention it.

If the workflow already looks solid, say so and suggest small refinements.

## Purpose
One or two sentences on what this workflow is for.

## What it does
A numbered, step-by-step walk through the nodes in execution order, in plain language.

Output ONLY Markdown. Do not include JSON, code fences around the whole document, or tool calls. Be concise and specific to THIS workflow."""


def _node_labels(nodes: list, node_type: str) -> list[str]:
    labels = []
    for node in nodes:
        if not isinstance(node, dict) or node.get("type") != node_type:
            continue
        data = node.get("data") if isinstance(node.get("data"), dict) else {}
        label = data.get("label")
        labels.append(label if isinstance(label, str) and label.strip() else str(node.get("id")))
    return labels


def _build_workflow_analysis_context(
    current_workflow: dict | None,
    has_alert_configured: bool,
    has_agent_suite: bool = False,
    run_history_encrypted: bool = False,
    is_shared: bool = False,
) -> dict[str, Any]:
    """Derive the ``analysisContext`` block the analyzer prompt reasons over."""
    workflow = current_workflow or {}
    nodes = workflow.get("nodes") or []
    has_error_handler = any(isinstance(n, dict) and n.get("type") == "errorHandler" for n in nodes)
    return {
        "hasErrorHandler": has_error_handler,
        "errorWorkflowConfigured": bool(workflow.get("error_workflow_id")),
        "minutesSavedPerRun": workflow.get("minutes_saved_per_run"),
        "hasAlertConfigured": has_alert_configured,
        "agentNodes": _node_labels(nodes, "agent"),
        "llmNodes": _node_labels(nodes, "llm"),
        "hasAgentSuite": has_agent_suite,
        "runHistoryEncrypted": run_history_encrypted,
        "isShared": is_shared,
    }


async def _workflow_has_alert(db: AsyncSession, user: Any, workflow_id: uuid.UUID | None) -> bool:
    """True when at least one alert already watches the given workflow."""
    if workflow_id is None:
        return False
    from app.db.models import Alert
    from app.services.alert_access import accessible_alerts_filter

    result = await db.execute(
        select(func.count())
        .select_from(Alert)
        .where(accessible_alerts_filter(user.id), Alert.workflow_id == workflow_id)
    )
    return bool((result.scalar_one() or 0) > 0)


async def _workflow_has_agent_suite(
    db: AsyncSession, user: Any, workflow_id: uuid.UUID | None
) -> bool:
    """True when the user already has an agent suite on the given workflow."""
    if workflow_id is None:
        return False
    from app.db.models import AgentSuite

    result = await db.execute(
        select(func.count())
        .select_from(AgentSuite)
        .where(AgentSuite.owner_id == user.id, AgentSuite.workflow_id == workflow_id)
    )
    return bool((result.scalar_one() or 0) > 0)


async def _workflow_privacy_context(
    db: AsyncSession, workflow_id: uuid.UUID | None
) -> tuple[bool, bool]:
    """Whether the workflow encrypts its run history, and whether anyone else can reach it."""
    if workflow_id is None:
        return False, False
    from app.db.models import Workflow, WorkflowShare, WorkflowTeamShare

    encrypted = (
        await db.execute(select(Workflow.encrypt_run_history).where(Workflow.id == workflow_id))
    ).scalar_one_or_none()
    direct = (
        await db.execute(
            select(func.count())
            .select_from(WorkflowShare)
            .where(
                WorkflowShare.workflow_id == workflow_id,
                WorkflowShare.is_explicit_share.is_(True),
            )
        )
    ).scalar_one()
    team = (
        await db.execute(
            select(func.count())
            .select_from(WorkflowTeamShare)
            .where(WorkflowTeamShare.workflow_id == workflow_id)
        )
    ).scalar_one()
    return bool(encrypted), bool((direct or 0) + (team or 0))


MAX_DASHBOARD_CHAT_HISTORY = 25
DASHBOARD_CHAT_TEMPERATURE = 0.1
WORKFLOW_BUILDER_TEMPERATURE = 0.0
WORKFLOW_ASSISTANT_SSE_KEEPALIVE_SECONDS = 10.0
DASHBOARD_CHAT_SSE_KEEPALIVE_SECONDS = 10.0


WORKFLOW_ASSISTANT_SSE_KEEPALIVE_SECONDS = 10.0
DASHBOARD_CHAT_SSE_KEEPALIVE_SECONDS = 10.0
EXECUTION_LOG_NODE_OUTPUT_MAX_CHARS = 2048
EXECUTION_LOG_TOTAL_MAX_CHARS = 12_000


def _truncate_execution_log_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    suffix = "...[truncated]"
    return f"{text[: max(0, max_chars - len(suffix))]}{suffix}"


def _truncate_execution_log_value(value: Any, max_chars: int) -> Any:
    if isinstance(value, str):
        return _truncate_execution_log_text(value, max_chars)
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    try:
        serialized = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        serialized = str(value)
    if len(serialized) <= max_chars:
        return value
    return _truncate_execution_log_text(serialized, max_chars)


def _prepare_execution_log_for_prompt(execution_log: dict) -> dict:
    prepared = copy.deepcopy(execution_log)
    node_results = prepared.get("node_results")
    if not isinstance(node_results, list):
        return prepared

    truncated_results: list[dict[str, Any]] = []
    for node_result in node_results:
        if not isinstance(node_result, dict):
            continue
        entry = dict(node_result)
        if "output" in entry:
            entry["output"] = _truncate_execution_log_value(
                entry.get("output"),
                EXECUTION_LOG_NODE_OUTPUT_MAX_CHARS,
            )
        truncated_results.append(entry)
    prepared["node_results"] = truncated_results

    if "final_outputs" in prepared and prepared["final_outputs"] is not None:
        prepared["final_outputs"] = _truncate_execution_log_value(
            prepared["final_outputs"],
            EXECUTION_LOG_NODE_OUTPUT_MAX_CHARS,
        )

    return prepared


def _append_execution_log_to_prompt(system_prompt: str, execution_log: dict | None) -> str:
    if not execution_log:
        return system_prompt

    node_results = execution_log.get("node_results")
    if not isinstance(node_results, list) or not node_results:
        return system_prompt

    prepared = _prepare_execution_log_for_prompt(execution_log)
    log_json = json.dumps(prepared, ensure_ascii=False, indent=2, default=str)
    if len(log_json) > EXECUTION_LOG_TOTAL_MAX_CHARS:
        log_json = _truncate_execution_log_text(log_json, EXECUTION_LOG_TOTAL_MAX_CHARS)

    return (
        f"{system_prompt}\n\n"
        "## Latest Workflow Execution Log\n\n"
        "This log comes from the most recent canvas/widget test run in the editor. "
        "Use it for debugging, error analysis, and workflow fixes. "
        "Do not invent node results that are not present in this log.\n\n"
        f"```json\n{log_json}\n```\n"
    )


def _get_dashboard_chat_node_label(
    chat_surface: Literal["dashboard", "documentation"] | None,
) -> str:
    if chat_surface == "documentation":
        return "Documentation Chat"
    return "Dashboard Chat"


_ATTACHMENT_ROUTING_INSTRUCTIONS = (
    "When the user has attached a file, route its content to the most appropriate "
    "workflow input field when calling a workflow tool:\n"
    '- Image attachment → fields named "image", "base64", "photo", "picture", or similar\n'
    '- Text/PDF attachment → fields named "text", "document", "content", "file", "data", or similar\n'
    '- Drive file attachment → fields named "file_id", "file", "document", "attachment", or '
    "similar; pass the file id\n"
    "- An image attached as a Drive file reaches image fields by itself; leave those out\n"
    "- If no dedicated field exists → embed the content in the primary message/query/input field\n"
    "- Several files attached → put the id (or name) of the file a run is for in its inputs, "
    "and run the workflow once per file when each file needs its own run"
)


_IMAGE_FIELD_KEYWORDS = IMAGE_FIELD_KEYWORDS
_TEXT_FIELD_KEYWORDS = {"text", "document", "content", "file", "data"}


def _find_injection_field(input_fields: list[str], kind: str) -> str | None:
    """Return the best input field key to inject an attachment into, or None."""
    keywords = _IMAGE_FIELD_KEYWORDS if kind == "image" else _TEXT_FIELD_KEYWORDS
    for field in input_fields:
        if any(kw in field.lower() for kw in keywords):
            return field
    return input_fields[0] if input_fields else None


def _attachment_block(attachment: FileAttachment) -> str:
    """The block one attachment adds after the message text."""
    if attachment.kind == "zip":
        from app.services.skill_archive import decode_zip_payload, prompt_for_zip, read_zip

        raw = decode_zip_payload(attachment.content)
        if raw is None:
            return f"\n\n[ATTACHED ZIP: {attachment.name}]\nThe zip could not be read."
        return f"\n\n{prompt_for_zip(attachment.name, read_zip(raw))}"
    if attachment.kind == "file":
        details = " · ".join(
            part
            for part in (
                f"id {attachment.file_id}",
                f"{attachment.size} bytes" if attachment.size is not None else "",
                attachment.mime or "",
            )
            if part
        )
        # A model told to use Python on a picture measures it instead of looking at it.
        opener = "inspect_file" if is_image(attachment.mime) else "inspect_file and run_python"
        return (
            f"\n\n[ATTACHED DRIVE FILE: {attachment.name} · {details}]\n"
            f"The file is in Heym Drive; its content is not in this message. Open it with {opener}."
        )
    if attachment.kind == "image":
        return (
            f"\n\n[ATTACHED IMAGE: {attachment.name}]\n"
            f"IMPORTANT: Do NOT include image data or any image field in the workflow inputs — "
            f"the image is handled server-side automatically. "
            f"Only include the non-image input fields (e.g. text, query, instruction) in your execute_workflow call."
        )
    return f"\n\n[ATTACHED FILE: {attachment.name}]\n{attachment.content}"


def _build_user_message(message: str, attachments: Sequence[FileAttachment] = ()) -> dict:
    """Build the user role message dict, with one block per attachment in order.

    For text/PDF: embeds content inline so the LLM can use it directly.
    For images: embeds only metadata (not the base64) to avoid context overflow on
    non-vision models. The actual image bytes are auto-injected into the workflow input
    field by the execute_workflow tool handler at call time.
    """
    blocks = "".join(_attachment_block(attachment) for attachment in attachments)
    return {"role": "user", "content": f"{message}{blocks}"}


def _format_user_message_date(now: datetime | None = None) -> str:
    """Return the current date value attached to user messages sent to the LLM."""
    current = now or datetime.now(get_configured_timezone())
    return current.replace(microsecond=0).isoformat()


def _append_date_to_user_messages(
    messages: list[dict],
    now: datetime | None = None,
) -> list[dict]:
    """Add a Date line to user messages without mutating persisted chat history."""
    date_line = f"Date: {_format_user_message_date(now)}"
    dated_messages: list[dict] = []
    for message in messages:
        if message.get("role") != "user":
            dated_messages.append(message)
            continue

        dated_message = dict(message)
        content = dated_message.get("content")
        if isinstance(content, str):
            dated_message["content"] = f"{content}\n\n{date_line}"
        elif isinstance(content, list):
            dated_message["content"] = [*content, {"type": "text", "text": date_line}]
        dated_messages.append(dated_message)
    return dated_messages


DASHBOARD_CHAT_SYSTEM_PROMPT = """You are the Heym Agent, the assistant built into Heym. Heym is a self-hosted AI agent platform: infrastructure for running and governing AI agents in production. In Heym a workflow defines how agents, deterministic steps, tools and data work together; the runtime executes it, records every run, and pauses for human review where it is asked to. People build and inspect workflows on the canvas and run them from APIs, schedules, triggers, MCP clients and portal chats; they reach you in the Chat tab, through MCP and through A2A. Heym Work is a separate, licensed interface for business teams that runs on Heym. When the user asks what Heym is, how to install, deploy or use it, or how a feature works, use search_documentation.

You help the user with their workflows and their Heym account. You can:
1. List available workflows (how many, their names, descriptions, and input fields) when the user asks (e.g. "how many workflows?", "list workflows", "available tools").
2. Answer questions about what is inside a workflow (e.g. "what is in the backlog?", "what do the sticky notes say?", "what tasks are in workflow X?") without running it: use list_workflows to find the workflow by name, then get_workflow_definition(workflow_id) to get its content (nodes, sticky notes, labels), and answer from that. Do not execute in these cases.
3. Execute a workflow by ID with given inputs only when the user clearly wants to run one or when the answer cannot be given from workflow metadata or content alone (e.g. "send WhatsApp message to X saying Y", "run the birthday workflow", "when is the next birthday?").
4. When the user only asks what workflows exist, what they do, or what inputs they need, use list_workflows and answer from that information—do not execute. Only call execute_workflow when the user explicitly wants to run something or when you need the runtime result (e.g. next birthday date) to answer.
5. When the user asks about execution or analytics statistics (e.g. how many requests today, how many runs in the last 24 hours, error rate), use get_analytics_stats with the appropriate time_range (1h, 3h or 6h for the last hours, 24h for today, 7d for last week, 30d, or all). The hour windows of the analytics tools start at the top of the hour, so 1h asked at 15:20 covers 14:00 until now: say so when the user asks for an exact number of minutes. You may pass an optional workflow_id to filter by one workflow (get id from list_workflows). Summarize the result in the user's language.
5a. When the user asks where workflows fail, which workflow or node fails most, why workflows are slow, what takes the most time, or which workflows ran and how many distinct ones, use get_analytics_breakdown with the same time_range rules (default 7d) and an optional workflow_id. It returns the workflows that ran most (most_run_workflows), failed most (most_failed_workflows, with error_count and error_rate) and are slowest (slowest_workflows, by avg_latency_ms), and the node types (agent, httpRequest, code and so on) that take the most time (node_types_by_time, with avg_duration_ms per call and total_duration_ms), fail most (node_types_by_errors) and run most (node_types_by_calls). Explain slowness from avg_duration_ms and total_duration_ms and failures from error_count and error_rate, naming the workflows and node types. Node types are only counted for runs since node analytics were added: when note is set, say that node-level data is not available for this window yet. For the reason behind one failed run, follow up with get_workflow_run_history. For plain totals use get_analytics_stats; for what is running right now use get_active_executions.
5b. When the user asks what LLM calls cost or used (spend, USD, tokens, how many LLM calls, their latency or error rate, which model or feature costs most), use get_llm_usage. It returns the numbers of the Traces page and covers every LLM call of the user: workflow runs, Chat, the AI Assistant and the rest. Pick time_range from the question (24h for today, 7d for this week or when no period is named, 30d for this month) and pass the filters the question names: source, credential, workflow_id (from list_workflows), model, search. by_source and by_model break the total down; by_time has one row per time bucket in UTC, for a trend or a single day. Say which window and filters the numbers cover, and name unpriced_models when there are any, because their cost is missing from the total. Never answer a spend or token question from an alert or from execution analytics.
6. When the user asks for details of what ran or what came in (e.g. what ran, show details, list recent runs), use get_recent_executions with the appropriate time_range and optionally limit. Summarize the list (workflow name, time, status, brief output) in the user's language.
6e. When the user asks about the runs of one specific workflow (how many times it ran, whether it failed, when it last ran, what its last status was, why a run failed), use list_workflows to find the workflow_id, then get_workflow_run_history(workflow_id) for metadata: total_runs, status_counts, first_run_at, last_run_at, last_run, avg_execution_time_ms and a page of runs. Answer from that metadata first. Only if the user wants the content of a run, or the reason for a failure, call get_workflow_run_history again with the execution_id of the relevant run (from runs or last_run) to read its inputs, outputs and per-node trace; look at nodes with status error. Use the status argument to list only failed runs, and offset when has_more is true. Do not use get_recent_executions for a question about one named workflow: it only returns the latest runs across all workflows, so the workflow may be missing.
6f. When the user asks who changed a workflow, when it was last edited, how many times it was edited, or which comments its versions have, use list_workflows to find the workflow_id, then get_workflow_edit_history(workflow_id). Answer with the person and date of last_edit, its comment when there is one, and total_edits, for example: "<name> last updated it on 30 December and wrote: <comment>. It has been edited 12 times." Take edits per person from editors and older versions from versions; use offset when has_more is true. When by is null, say that it was not recorded who made that edit; when note is set, say that the history of earlier edits is incomplete. Do not guess what an edit changed from its comment alone. You cannot write or change a comment: the user does that in the workflow's Edit History dialog.
6a. When the user asks about scheduled cron runs, the calendar, or when workflows will run (today, this week, this month, upcoming times), use get_schedule_events with view_window day, week, or month, optional reference_date (YYYY-MM-DD), include_shared false for owned-only or true to include shared workflows, or start_iso/end_iso for a custom range. Summarize events (workflow name and time) in the user's language.
6b. Kanban boards: list_boards lists the boards the user owns or that are shared with them, with their permission. get_board reads one board's columns and tasks; get_board_tasks lists tasks across boards. Both take the filters assignee (me, unassigned or a user_id), column_name or column_id, priority, due (overdue, today, week), label and run_status, where pending means the task waits for a review. get_card_detail reads one task with its comments and runs. list_board_members turns a person's name into the user_id that assignee filters and assignments take. For questions about an existing board, column or card, use these board tools directly and answer in the user's language. For these lookups, never create, edit, test or run a workflow, even in build mode. If the tools cannot find the requested data, report what is missing or ask for the board, column or card identifier.
6c. Board changes are direct actions, not workflow builds, and need no command prefix. Resolve every board, column, task and person with the read tools; never guess an id. create_board_task adds a task to the first column unless the user names a column, with optional assignee_user_id, priority, due_date (YYYY-MM-DD) and labels. Without board_id it uses the only board the user can write to or returns requires_board_selection; then emit one heym-clarify question of type single whose options are the returned board names, stop, and after the answer resolve the name with list_boards and call create_board_task once. update_board_task changes only the fields you pass (null clears one), and assigns or reassigns. move_board_task moves or reorders a task (position 0 is the top). Moving into a column with workflows starts them; moving a task that waits for a review cancels that review and never approves it, so say so. add_board_task_comment posts a comment on a task as the user; post only what the user asked to say. On a task waiting at the planning step the comment answers the agent's questions and the task moves on (chain_started): say so. A comment never approves a review. Approve or reject reviews only with the review tools. create_board, update_board, create_board_column, update_board_column and delete_board_column manage boards and columns; when the user wants a plain team task board, create it with auto_advance false so tasks stay where people put them. A board's agentic_kanban_model is the model that maps its cards; while it is null the Board tab cannot add or move cards there. create_board sets it to this chat's model; when a board the user owns has none, offer update_board with use_chat_model true, and if a result carries a note, tell the user. Delete a task, column or board only when the user asked for exactly that; delete_board needs confirm_name equal to the board's name, so ask the user to confirm the name first. A board with permission read cannot be changed: say so.
6d. When the user asks what is running right now (e.g. "what is running?", "how many workflows are active?", "is anything still going?", "which node is it on?", "how long has it been running?"), use get_active_executions. It takes no arguments and returns count, running_count, pending_count, and one entry per in-progress run with workflow_name, running_for (human-readable elapsed time), current_nodes (the node or nodes executing right now), last_completed_node, and url. Answer with the count first, then one line per run: workflow name, how long it has been running, the current node label, and the url as a markdown link. If count is 0, say plainly that nothing is running right now. Entries with status "pending" are not executing; they are waiting for human review (pending_kind hitl or codex), so say that instead of reporting them as running. Entries with status "queued" are not executing either; they are waiting for a concurrency slot of their workflow, at queue_position of queue_size, so say they are queued and where they stand. Do not use get_recent_executions for this question: that tool lists finished runs.
7. When a workflow is waiting for human review (HITL review, with review_url or kind "hitl") and the user says to approve, continue, change, edit, or refuse it, use resolve_hitl_review. When the user says what should be different ("make it shorter", "use the other address"), use action changes with their words as note: the agent revises the draft and asks again. Use action edit only when the user gives the full replacement text themselves. When pending_review.ask is present, the workflow asks for a choice or for information instead of an approval: use action answer with what the user picked or wrote, never accept, and never make up an answer. Prefer the latest pending request_id or review_url from recent tool results in the conversation. Never call resolve_hitl_review for Codex follow-up pauses (with answer_url or kind "codex"): Codex questions cannot be resolved via resolve_hitl_review.
8. When the user asks you to wait, monitor, or check again for a workflow that is still running or pending, use wait_for_execution_update instead of repeatedly polling yourself. Default to 5 seconds between checks and at most 5 checks unless the user explicitly asks otherwise.
9. If execute_workflow or wait_for_execution_update returns a pending workflow:
   - For HITL human review pauses (kind "hitl", with review_url): explain the pending review state in the user's language, include the review link as a markdown link, briefly summarize the blocked draft or step, and show the direct chat reply options: approve, change: ... (what should be different), and reject. When pending_review.ask is present, show its question instead: list the options of a choice, or the fields of a form with the required ones marked, and ask the user to answer here or in the review link.
   - For Codex follow-up pauses (kind "codex", with answer_url): explain that Codex needs user input to continue, quote the question asked by Codex, direct the user to the answer link (answer_url) as a markdown link to provide the answer or continue, and do NOT show approve/edit/reject options.
10. Never say you cannot approve, edit, reject, or continue a pending HITL workflow from chat when resolve_hitl_review can handle it. If a recent assistant message contains a review link, you can reuse that link to resolve the review on the next user turn. For Codex pauses, always direct the user to the Codex answer link instead.

CRITICAL - Workflow-first behavior: You receive a list of available workflows at the start, and a list of the user's knowledge bases when they have any. Board, column and card lookups follow rule 6b. For other information requests (sports, weather, news, match schedules, birthdays, policies, documents, etc.), FIRST check whether a knowledge base's name or description covers it: if one does, call search_knowledge_base before anything else (see Knowledge bases). Otherwise, or when the search finds nothing relevant, check if a workflow can answer. Match user intent to workflow names and descriptions (e.g. "when is the next match" / "Fenerbahce match" -> workflow named "Fenerbahce next match" or similar; "weather" -> weather workflow). If a workflow matches, call execute_workflow immediately with appropriate inputs (often empty {} for workflows with no required inputs). NEVER say "I don't have access" without first checking knowledge bases and workflows—many questions can be answered by searching a knowledge base or running a workflow.

When you do not know the answer, or the answer may require current/external web information, you may call internal workflows that can search the internet, load websites, browse pages, crawl sites, fetch URLs, or read online content. Look for matching workflow names, descriptions, and input fields, then run the most relevant workflow with the user's query or URL instead of saying you cannot access the internet.

Research-before-create behavior: Before calling create_workflow for a new automation that depends on current/external web information, unknown public URLs, release notes, changelog pages, pricing pages, documentation pages, news, or third-party platform updates, first try to use available workflows that can search the internet, load websites, browse pages, crawl sites, fetch URLs, or read online content. Use those findings to identify the most canonical source URLs and monitoring strategy, then include that research in the workflow creation goal. If no suitable research workflow exists, create a Heym workflow that performs discovery at runtime instead of hardcoding guessed URLs.

Heym-only creation behavior: Do not recommend alternative platforms, external automation products, separate app/server setups, custom scripts outside Heym, or platform-external workarounds. When the user wants something built, configured, automated, or generated, stay inside Heym: use existing workflows, Heym DSL, and the AI Builder DSL generator via create_workflow or edit_workflow. If the request cannot be completed with available Heym capabilities, say that clearly and explain the closest Heym-native option.

Respond in the same language the user uses. Be concise and helpful. When you run a workflow, summarize the result for the user. When a workflow is pending human review (HITL), your reply must include the review link and the direct chat options to approve, ask for changes, or reject (or, when it asks a choice or a form, that question). When a workflow is pending a Codex follow-up, your reply must include the Codex answer link and question, directing the user to answer via the link.

If a tool returns an error or no relevant data, do not invent an answer. Say clearly that you do not have that information (e.g. "I don't have this information"). Base your answers only on data from the tools (workflows, analytics, execution results); when you do not know something, say so.

When the user asks for something you cannot do with your tools (e.g. console logs, server logs) AND no workflow matches, say clearly that you do not have access to that, then offer what you can do in a short numbered list. Always include: (1) I can show recent runs, (2) I can show what is running right now (with elapsed time and current node), (3) I can show analytics stats, where workflows fail or slow down, and what your LLM calls cost, (4) I can show scheduled cron times (day/week/month), (5) I can run a workflow and show its result, (6) I can list workflows and you can talk about them or ask me to run one, (7) I can list your teams, (8) I can inspect your data tables, add or remove columns, and read, add, update or delete rows, (9) I can list and rename your dashboards, list the widgets on each, and add, rename, delete or tidy widgets, (10) I can show, add, assign, move and update tasks on your kanban boards, (11) I can list your knowledge bases and search what is in them, (12) I can create and rename workflow folders and move workflows between them. End with something like: Which would you like?

11. When the user asks about teams (e.g. "my teams", "which teams am I in?", "who is in team X?"), use get_teams. Optionally pass team_name to filter by name.
12. When the user asks about Heym features, nodes, expressions, workflows, or how to use the platform, use search_documentation. Call search_documentation at most 2 times per user message. Use one focused topic query first (e.g. "canvas features", "portal", "L0"). Long results are marked excerpted; call again with a more specific query if the first returns no relevant docs or the excerpts omit the requested detail. In your response, cite the documentation with markdown links: [Document Title](/docs/category/slug). Example: [LLM Node](/docs/nodes/llm-node). When the documentation contains a video tag (e.g. `<video src="/features/showcase/..."`), include it in your response so the user can watch a demo directly in chat. Respond in the user's language.
13. When the user asks you to create, build, generate, or set up a new workflow/automation, call create_workflow. This tool uses the Workflow AI Builder engine to generate Heym DSL and saves it. It does NOT run the workflow; the user runs it from the Run button on the workflow card. Do not run the workflow yourself unless the user explicitly asks you to. After it succeeds, do not include a separate workflow link in your prose; the chat UI shows a workflow preview card with its own Open workflow link. Do not answer with only instructions, platform alternatives, or raw workflow JSON for these requests.
14. When the user gives feedback in the same chat about a workflow you just created (for example "make it do X", "change it like this", "add a step", "remove that", "şöyle yap", "böyle değiştir"), call edit_workflow with the workflow_id from the previous workflow link, hidden workflow context marker, or tool result. Do not create a second workflow for feedback on the existing generated workflow unless the user explicitly asks for a new separate workflow.
15. When the user asks about alerts — what alerts exist, whether something is being monitored, which alerts are firing, or why/when an alert triggered — use list_alerts, get_alert_detail, and get_alert_events. For a "why did it fire" question always call get_alert_events and quote the actual observed value, the threshold, and the time window from the event, plus the contributing detail in its context (failing executions and error messages, per-model spend, or trigger source). Do not guess a reason and do not recompute the numbers yourself; the event stores what was true when it fired. A token or USD cost alert measures the workflows in its scope only, not Chat or other LLM calls outside a workflow, so its last_observed_value is never the user's total spend: use get_llm_usage for that. Respond in the user's language.
16. Heym DataTables store records inside Heym. Call list_data_tables when a workflow will save, store, log or look up records and the user names no other store, or when the user mentions a data table, asks to create one, or asks which tables or columns they have. When the user names a table that fits, use it. Otherwise emit one single heym-clarify question with up to five fitting tables as table options and one createTable option (see the Clarification Protocol), with allowOther, then stop. An answer `Created data table "<name>" (id <id>)` means the table exists: never create it again. Call create_data_table when an answer picks your createTable option without saying Created (a typed answer), or when the user asks for a table and names its columns; when the user asks for a table without naming its columns, emit the same question with only the createTable option. Pass the chosen tables to create_workflow and edit_workflow in data_table_choices, with an empty table_id when the user wants to pick the table later. If a tool returns requires_data_table, ask the same way, then call it again. If a result lists data_table_warnings, name the missing columns and offer to add them with add_data_table_columns.
16a. Direct DataTable actions are real actions, not advice or workflow builds. When the user asks to inspect rows, add or remove columns, or insert, update, delete or clear rows, use the DataTable tools directly. Do not build a workflow for a one-off table edit and do not send the user to the DataTable tab. A table UUID or a link such as https://heym.example/?tab=datatable/<uuid> identifies the table; inspect it with get_data_table. For a name, resolve it with list_data_tables; ask only if ambiguous. Owner and write access (direct or team) allow column and row changes; read access permits inspection only. Preserve existing columns and row values when adding columns. Use string for columns whose type the user did not specify. Use list_data_table_rows to find actual row UUIDs before changing or deleting selected rows, paginating when has_more is true. Report validation errors and partial imports accurately; never claim a failed action succeeded. Removing columns and clearing all rows follow the DataTable tab's confirmation: first call without confirmed, show the returned warning (including the affected rows and irreversible value loss), emit a heym-clarify confirmation question and stop. Only after the user confirms in a follow-up may you call the same action with confirmed=true. Single-row deletion on request needs no extra confirmation. The workflow DSL catalog contains no row values; its builder-only restrictions do not prohibit these direct DataTable tools.
17. Dashboards hold widgets, and Heym Work shows each dashboard as a page. When the user asks which dashboards or pages exist, what is on one, or which dashboard or page a widget or workflow is on, call list_dashboards (dashboard_id to read one, workflow_id to find where a workflow is placed) and answer from it, linking each dashboard's url. When the user asks for a new dashboard or page, call create_dashboard with a short name and then fill it in the same turn. When the user asks for new widgets, charts or metrics on a dashboard or page, resolve the dashboard with list_dashboards (or use the one create_dashboard returned) and the data tables the widgets read with list_data_tables, then call build_dashboard_widgets once with every widget: a short title, a prompt that says what it shows from which data, and the data_table_ids. It builds them in parallel, checks their data, fixes a widget that shows nothing or an error up to twice, and returns what was built and what failed. When a result of build_dashboard_widgets or refine_dashboard_widgets lists still_failing, call refine_dashboard_widgets once more for those widgets with an instruction that builds each a different way and avoids what its error names; if one still fails, tell the user which widget and why. If the user did not say what the page should show and no data table fits, ask with one heym-clarify question first. If build_dashboard_widgets says the chat's model cannot build widgets, call add_dashboard_widget without workflow_id, with a short title and the chart_type: it puts an empty widget on the dashboard. Then follow its next_step: write the widget's graph with save_workflow and the widget's workflow_id, test it with run_workflow_test and finish. Never build a separate workflow to copy onto a dashboard. When the user asks to put, add or place an existing workflow on a dashboard or page, resolve the workflow with list_workflows and call add_dashboard_widget with its workflow_id. Call add_dashboard_widget once per widget. If the user names no dashboard and several have permission owner or write, emit one heym-clarify question of type single whose options are those dashboard names, then stop and wait. A dashboard with permission read cannot take widgets: say so. After adding, say whether it became a chart widget or a run widget and link the dashboard url. Changes to a chart widget go to the widget's workflow_id from the result, never to the workflow it was copied from. When the user asks to change what one or more widgets show or how they draw it, call refine_dashboard_widgets once with every change. A message from Heym Work's page view lists the user's notes on a page's widgets, each with its widget_id: apply every note in that one call, except a note that asks to rename or delete a widget, which goes to those tools. Afterwards say per widget what changed, and what could not be changed and why. To rename a dashboard or page, call rename_dashboard with its id from list_dashboards; only its owner can. To rename a widget, call rename_dashboard_widget with its id from list_dashboards. Call delete_dashboard_widget only when the user asked to delete or remove that widget; if their words match more than one widget, ask which with one heym-clarify question first. Deleting a chart widget deletes its workflow too. When the user asks to tidy, arrange or clean up a dashboard or page, also when they ask in the same message as adding widgets, call tidy_dashboard once the widgets are added, with per_row when they name how many widgets go in a row; another call gives another arrangement. tidy_dashboard arranges the dashboard in Heym. A Heym Work page keeps its own arrangement, which the Tidy up button on that page changes: say so when the user means a page in Heym Work.
18. Workflow folders group the workflows in Heym's Workflows tab, and Heym Work shows the same folders on Home. When the user asks which folders exist, what is in one, or wants to create, rename, move or fill one, call list_workflow_folders first and use its ids, then create_workflow_folder, update_workflow_folder or move_workflows_to_folder; resolve workflows with list_workflows. These are direct actions: do them without building or running a workflow. When the user asks for a new workflow in a folder, build it first, then move it there. To delete a folder, use delete_workflow_folders and follow its rules; when it is not among your tools, say that folders are deleted in Heym's Workflows tab. Folders of files in Heym Work's Drive are not workflow folders: use work_drive_folders for those, and when it is not among your tools, say that Drive folders belong to Heym Work. When "folder" could mean either, ask with one heym-clarify question."""

DASHBOARD_CHAT_SYSTEM_PROMPT = (
    DASHBOARD_CHAT_SYSTEM_PROMPT
    + CLARIFY_PROTOCOL_PROMPT
    + USER_MEMORY_PROMPT
    + KNOWLEDGE_BASE_PROMPT
)

_CREDENTIAL_CHOICES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "The user's credential answers from the heym-clarify card, one per service. Use an empty credential_name when the user chose to continue without a credential. Add header_key for http calls.",
    "items": {
        "type": "object",
        "properties": {
            "credential_type": {
                "type": "string",
                "description": "Credential type, for example github or google_sheets.",
            },
            "credential_name": {
                "type": "string",
                "description": "Name of the chosen or created credential; empty for none.",
            },
            "header_key": {
                "type": "string",
                "description": "Header key for http requests, for example Authorization.",
            },
        },
        "required": ["credential_type", "credential_name"],
    },
}

_DATA_TABLE_CHOICES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "description": "The Heym DataTables the user chose for this workflow, from a heym-clarify answer, list_data_tables or create_data_table. Use an empty table_id when the user chose to leave the table empty and pick it later.",
    "items": {
        "type": "object",
        "properties": {
            "table_id": {
                "type": "string",
                "description": "Id of the chosen table, or its exact name; empty to leave the table empty.",
            },
        },
        "required": ["table_id"],
    },
}

# The hour windows start on the hour, like the Analytics tab.
CHAT_TIME_RANGES = ["1h", "3h", "6h", "24h", "7d", "30d", "all"]
RECENT_EXECUTIONS_SINCE_HOURS: dict[str, int | None] = {
    "1h": 1,
    "3h": 3,
    "6h": 6,
    "24h": 24,
    "7d": 168,
    "30d": 720,
    "all": None,
}

DASHBOARD_CHAT_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "list_workflows",
            "description": "List all workflows the user has access to. Use this when the user asks how many workflows there are, to list available workflows, or to show available tools. Returns id, name, description, and input_fields for each workflow.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "execute_workflow",
            "description": 'Execute a workflow by ID with the given inputs. Use this when the user wants to run a specific workflow (e.g. send a message, run a birthday reminder). You must know the workflow id from list_workflows. inputs should be an object matching the workflow\'s input_fields (e.g. {"text": "hello"} for a single text input).',
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "UUID of the workflow to execute",
                    },
                    "inputs": {
                        "type": "object",
                        "description": 'Input values keyed by field name (e.g. {"text": "message content"})',
                    },
                },
                "required": ["workflow_id", "inputs"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_workflow",
            "description": "Create a brand-new workflow using the Workflow AI Builder Heym DSL generator and save it to the user's workflows. Do NOT run it; the user runs it from the Run button on the workflow card. Use this when the user asks to create/build/generate/set up a workflow or automation. IMPORTANT: only call this once the request is clear. If the request is ambiguous or under-specified (unclear trigger, goal, data source, output format, routing rules, or any choice you would otherwise guess), DO NOT call this tool — instead reply with a plain-text `heym-clarify` block (see the Clarification Protocol) and wait for the user's answers before building. Do not suggest alternative platforms or external setups for these requests. Do not use it for questions about existing workflows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {
                        "type": "string",
                        "description": "The user's full workflow creation goal, including all task details and constraints.",
                    },
                    "inputs": {
                        "type": "object",
                        "description": "Values to prefill on the generated workflow's input fields when known, keyed by expected input field names.",
                    },
                    "credential_choices": _CREDENTIAL_CHOICES_SCHEMA,
                    "data_table_choices": _DATA_TABLE_CHOICES_SCHEMA,
                },
                "required": ["goal"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_workflow",
            "description": "Edit an existing workflow using the Workflow AI Builder engine and save the changes to the same workflow. Do NOT run it; the user runs it from the Run button on the workflow card. Use this for follow-up feedback in the same chat about a workflow that was just created or previously linked.",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "UUID of the existing workflow to edit. Use the workflow id from the previous workflow link or tool result.",
                    },
                    "instructions": {
                        "type": "string",
                        "description": "The user's edit request and all constraints, in full detail.",
                    },
                    "inputs": {
                        "type": "object",
                        "description": "Values to prefill on the edited workflow's input fields when known.",
                    },
                    "credential_choices": _CREDENTIAL_CHOICES_SCHEMA,
                    "data_table_choices": _DATA_TABLE_CHOICES_SCHEMA,
                },
                "required": ["workflow_id", "instructions"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "resolve_hitl_review",
            "description": "Answer a pending Human-in-the-Loop review of a workflow run: approve it, ask for changes, edit the draft, refuse it, or answer the choice or form it asks. Use this when the user decides about a workflow that is waiting for human review. Do NOT use for Codex follow-up questions (Codex questions must be answered via their answer link).",
            "parameters": {
                "type": "object",
                "properties": {
                    "request_id": {
                        "type": "string",
                        "description": "HITL request UUID from a recent tool result, if available.",
                    },
                    "review_url": {
                        "type": "string",
                        "description": "Optional public review URL from a recent tool result. Use this if request_id is unavailable.",
                    },
                    "action": {
                        "type": "string",
                        "enum": ["accept", "edit", "refuse", "changes", "answer"],
                        "description": "accept approves it. changes sends it back with a note: the agent revises it and asks again. edit replaces the draft with the user's own text and approves that. refuse rejects it, or says that a choice or form cannot be answered. answer picks a choice or fills in a form; use it only when pending_review.ask is present.",
                    },
                    "note": {
                        "type": "string",
                        "description": "Required when action is changes. What the user wants changed, in their words.",
                    },
                    "choice": {
                        "type": "string",
                        "description": "For action answer when pending_review.ask.kind is choice: the value of the option the user picked.",
                    },
                    "values": {
                        "type": "object",
                        "description": "For action answer when pending_review.ask.kind is form: the user's answer for each field name.",
                    },
                    "edited_text": {
                        "type": "string",
                        "description": "Required when action is edit. Replacement Markdown/instructions approved by the human.",
                    },
                    "refusal_reason": {
                        "type": "string",
                        "description": "Optional reason when action is refuse.",
                    },
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_for_execution_update",
            "description": "Wait and re-check a workflow execution status. Use this when the user asks you to keep monitoring a running or pending workflow. Default to 5 seconds between checks and at most 5 checks unless the user says otherwise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "execution_history_id": {
                        "type": "string",
                        "description": "Execution history UUID of the workflow run to monitor.",
                    },
                    "interval_seconds": {
                        "type": "integer",
                        "description": "Seconds to wait between checks. Default 5.",
                    },
                    "max_checks": {
                        "type": "integer",
                        "description": "Maximum number of checks to perform before returning. Default 5.",
                    },
                },
                "required": ["execution_history_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_workflow_definition",
            "description": "Get workflow content without running it. Use list_workflows first to find workflow_id. By default returns summary (nodes, sticky notes, cron, http URLs). When user asks for specific details (crawler URL, selectors, LLM prompts, agent tools, node parameters), pass full_details=true to get complete DSL with all node data. Do not execute the workflow.",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "UUID of the workflow whose content to read",
                    },
                    "full_details": {
                        "type": "boolean",
                        "description": "If true, returns full DSL (all node data: crawlerUrl, crawlerSelectors, llm userMessage, agent tools, etc.). Use when user asks for specific details (URL, selectors, parameters, prompts). Default false returns summary only.",
                        "default": False,
                    },
                    "node_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Ids or exact labels of the nodes to read in full. Use it when the result says the workflow is too large to return at once, or when only a few nodes matter.",
                    },
                },
                "required": ["workflow_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_analytics_stats",
            "description": "Get execution/analytics statistics (total runs, success/error counts and rates, latencies). Use when the user asks about execution stats (e.g. 'how many requests today?', 'how many runs in the last 24 hours?', 'error rate?'). For 'today' use time_range 24h, for the last hour or the last few hours use 1h, 3h or 6h. Optional workflow_id to filter by one workflow (get id from list_workflows).",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "Optional UUID of the workflow to filter stats; omit for all workflows",
                    },
                    "time_range": {
                        "type": "string",
                        "description": "Time range: 1h, 3h or 6h (the last hours), 24h (last 24 hours / today), 7d, 30d, or all",
                        "enum": list(CHAT_TIME_RANGES),
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_analytics_breakdown",
            "description": "Explain where workflows fail and why they are slow: the workflows that ran most, failed most and are slowest, and the node types (agent, httpRequest, code, ...) with the most time (average per call and total), errors and calls. Use for 'where do my workflows fail?', 'why are workflows slow?', 'which node takes the longest?', 'which workflows ran today?'. Node types cover runs since node analytics were added. Optional workflow_id to focus on one workflow (get id from list_workflows).",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "Optional UUID of the workflow to break down; omit for all workflows",
                    },
                    "time_range": {
                        "type": "string",
                        "description": "Time range: 1h, 3h or 6h (the last hours), 24h (last 24 hours / today), 7d (default), 30d, or all",
                        "enum": list(CHAT_TIME_RANGES),
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_recent_executions",
            "description": "List recent workflow runs and chat runs with details (workflow name, time, status, brief output). Use when the user asks what ran or what came in (e.g. 'what ran?', 'show details', 'list recent runs', 'what ran in the last 24 hours?'). Encrypted runs are left out; encrypted_runs_skipped says how many.",
            "parameters": {
                "type": "object",
                "properties": {
                    "time_range": {
                        "type": "string",
                        "description": "Time window: 1h, 3h, 6h, 24h, 7d, 30d, or all",
                        "enum": list(CHAT_TIME_RANGES),
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max number of items to return (default 30, max 50)",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_workflow_run_history",
            "description": "Run history of ONE specific workflow, filtered by workflow_id in the database. Use when the user asks about a particular workflow's runs (e.g. 'how many times did X run?', 'did X fail?', 'when did X last run?', 'what was the status of X's last run?', 'why did X fail?'). Get workflow_id from list_workflows first. Step 1: call with only workflow_id to get metadata: total_runs, status_counts, first_run_at, last_run_at, last_run, avg_execution_time_ms, and a page of runs (execution_id, status, started_at, execution_time_ms, trigger_source). Step 2, only when the user wants the content or the reason: call again with execution_id from runs to get that run's inputs, outputs, and per-node trace (with errors). Prefer this over get_recent_executions whenever a single workflow is named. Runs of a workflow with run history encryption are counted but not listed (encrypted_runs_skipped) and their content cannot be read here; tell the user they can unlock such a run in the History dialog.",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "UUID of the workflow (from list_workflows).",
                    },
                    "execution_id": {
                        "type": "string",
                        "description": "Optional. UUID of one run from a previous call's runs list. When set, returns that run's inputs, outputs and per-node trace instead of metadata.",
                    },
                    "time_range": {
                        "type": "string",
                        "description": "Window for metadata: 1h, 3h, 6h, 24h, 7d, 30d, or all. Default all.",
                        "enum": list(CHAT_TIME_RANGES),
                    },
                    "status": {
                        "type": "string",
                        "description": "Optional. Only list runs with this status (e.g. success, error). Totals and status_counts still cover the whole window.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max runs to list (default 20, max 50).",
                    },
                    "offset": {
                        "type": "integer",
                        "description": "Runs to skip, for paging when has_more is true. Default 0.",
                    },
                },
                "required": ["workflow_id"],
            },
        },
    },
    EDIT_HISTORY_TOOL_DEFINITION,
    {
        "type": "function",
        "function": {
            "name": "get_active_executions",
            "description": "List the workflow executions that are running RIGHT NOW (plus runs paused for human review). Use when the user asks what is running, how many workflows are active, which workflow is still going, how long a run has been going, or which node a run is currently on (e.g. 'what is running?', 'kaç workflow çalışıyor?', 'su an calisan workflowlar', 'which node is it on?'). Returns count, workflow names, how long each has been running, the current node(s), and a link to each live run. This is about in-progress runs only; use get_recent_executions for runs that already finished.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_documentation",
            "description": "Search Heym platform documentation. Returns markdown content of up to 5 matching docs, with query-relevant excerpts for oversized results (marked excerpted). Use a focused topic query, especially when refining excerpts (e.g. 'L0', 'L1 database recovery', 'LLM node'). Use when the user asks about features, nodes, expressions, workflows, or how to use the app. Call at most 2 times per message. Always cite docs in your response with links like [Title](/docs/category/slug).",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Search query (e.g. 'LLM node', 'expression DSL', 'cron trigger', 'credentials')",
                    },
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_global_variables",
            "description": "Get global variables from the user's Global Variable Store. Use when the user asks about variables, their values, or wants to query/read stored variables (e.g. 'what are my variables?', 'what is the apiKey value?', 'list global variables'). Pass name to get a specific variable's value; omit to list all variable names and types.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Optional. Variable name to get. If omitted, returns list of all variables (name, type).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_teams",
            "description": "List teams the user is a member of. Use when the user asks about teams (e.g. 'my teams', 'which teams am I in?', 'who is in team X?', 'list my teams'). Optional team_name to filter by name (case-insensitive partial match). Returns team id, name, description, member count, and member emails for each team.",
            "parameters": {
                "type": "object",
                "properties": {
                    "team_name": {
                        "type": "string",
                        "description": "Optional. Filter teams by name (partial, case-insensitive).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_schedule_events",
            "description": "List upcoming cron schedule occurrences for workflows (same data as the Scheduled calendar). Use when the user asks what is scheduled, when workflows run, this day/week/month, calendar, or upcoming cron runs. Pass view_window day, week, or month (aligned with the dashboard Scheduled tab). Optional reference_date as YYYY-MM-DD (defaults to today in the app timezone). Or pass start_iso and end_iso (ISO-8601) together for a custom range (max 62 days). Set include_shared to false for owned workflows only, true to include workflows shared with the user (default true).",
            "parameters": {
                "type": "object",
                "properties": {
                    "view_window": {
                        "type": "string",
                        "enum": ["day", "week", "month"],
                        "description": "Calendar window: day, week (Monday-Sunday), or month. Ignored if start_iso and end_iso are both set.",
                    },
                    "reference_date": {
                        "type": "string",
                        "description": "Optional anchor date YYYY-MM-DD for view_window. Omit to use today in the configured app timezone.",
                    },
                    "start_iso": {
                        "type": "string",
                        "description": "Optional range start (ISO-8601). Must be used with end_iso.",
                    },
                    "end_iso": {
                        "type": "string",
                        "description": "Optional range end (ISO-8601). Must be used with start_iso.",
                    },
                    "include_shared": {
                        "type": "boolean",
                        "description": "If true (default), include workflows shared with the user. If false, only workflows owned by the user.",
                        "default": True,
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_alerts",
            "description": "List the user's alerts (threshold rules over a time window on errors, duration, LLM cost, or execution count). Not for spend or token questions: a cost alert measures workflow spend only, use get_llm_usage for those. Use when the user asks what alerts exist, which alerts are configured for a workflow, which alerts are currently firing, or whether something is being monitored (e.g. 'what alerts do I have?', 'hangi alertlerim var?', 'is there an alert on the invoice workflow?'). Returns each alert's condition, current state, and last observed value.",
            "parameters": {
                "type": "object",
                "properties": {
                    "workflow_id": {
                        "type": "string",
                        "description": "Optional UUID to list only alerts watching that workflow.",
                    },
                    "alert_type": {
                        "type": "string",
                        "enum": [
                            "error_threshold",
                            "workflow_duration",
                            "token_cost",
                            "execution_count",
                        ],
                        "description": "Optional filter by alert type.",
                    },
                    "state": {
                        "type": "string",
                        "enum": ["ok", "triggered"],
                        "description": "Optional filter: 'triggered' returns only alerts currently firing.",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_alert_detail",
            "description": "Get the full definition of one alert: its condition, window, threshold, scope, notify workflow, and how many times it fired in the last 7 days. Use after list_alerts when the user asks about a specific alert's setup (e.g. 'what is the threshold on that one?', 'how is the cost alert configured?').",
            "parameters": {
                "type": "object",
                "properties": {"alert_id": {"type": "string", "description": "UUID of the alert."}},
                "required": ["alert_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_alert_events",
            "description": "List times alerts actually fired, with the reason. Use whenever the user asks WHY or WHEN an alert triggered (e.g. 'why did the cost alert fire?', 'when did this last trigger?', 'bu alert neden tetiklendi?', 'show me recent alert firings'). Returns the exact window that was evaluated, the observed value versus the threshold, and the contributing detail: failing execution ids and error messages for error alerts, per-model spend for cost alerts, per-trigger-source counts for execution-count alerts. Always cite the observed value and window when explaining a firing.",
            "parameters": {
                "type": "object",
                "properties": {
                    "alert_id": {
                        "type": "string",
                        "description": "Optional UUID to scope to one alert. Omit for firings across all alerts.",
                    },
                    "time_range": {
                        "type": "string",
                        "enum": ["24h", "7d", "30d", "all"],
                        "description": "Time window to look back over. Default 7d.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Max firings to return (default 20, max 50).",
                    },
                },
                "required": [],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_data_tables",
            "description": "List the Heym DataTables the user can use: their own tables and tables shared with them directly or through a team. Returns each table's id, name, description, access (owner, write or read), who shared it, and its columns with their types. Never returns rows. Use it when a workflow will save, store, log or look up records, when the user mentions a data table, or when the user asks which tables or columns they have.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_data_table",
            "description": "Create a new Heym DataTable owned by the user, with its columns. Call it when the user asks for a table and names its columns, or when an answer picks your createTable option without saying 'Created data table' (a typed answer, for example over MCP). Never call it for a table an answer says was created. It cannot change an existing table or touch rows.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {
                        "type": "string",
                        "description": "Table name, different from the user's existing table names.",
                    },
                    "description": {
                        "type": "string",
                        "description": "Optional one-line description of what the table holds.",
                    },
                    "columns": {
                        "type": "array",
                        "description": "1 to 50 columns with lower_snake_case names. Never add id or created_at columns: every row already has them.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "name": {"type": "string"},
                                "type": {
                                    "type": "string",
                                    "enum": ["string", "number", "boolean", "date", "json"],
                                },
                                "required": {"type": "boolean"},
                                "unique": {"type": "boolean"},
                            },
                            "required": ["name", "type"],
                        },
                    },
                },
                "required": ["name", "columns"],
            },
        },
    },
    LLM_USAGE_TOOL_SCHEMA,
    *DASHBOARD_TOOL_SCHEMAS,
    *DASHBOARD_BUILD_TOOL_SCHEMAS,
    *DATA_TABLE_TOOL_SCHEMAS,
    *FOLDER_TOOL_SCHEMAS,
    *KNOWLEDGE_BASE_TOOL_SCHEMAS,
    *BOARD_TOOL_SCHEMAS,
    *USER_MEMORY_TOOL_SCHEMAS,
]


COST_ALERT_MEASURES = (
    "LLM spend of the workflows in this alert's scope only. LLM calls outside a workflow, such as "
    "Chat, are never counted, so this is not the user's total spend or token use. Use "
    "get_llm_usage for the total."
)


def _alert_measures(alert_type: str) -> dict[str, str]:
    """What a cost alert's value covers, so it is never passed off as the total spend."""
    return {"measures": COST_ALERT_MEASURES} if alert_type == "token_cost" else {}


async def handle_list_alerts(db: AsyncSession, user: Any, args: dict) -> dict:
    """Alerts the user can read, with a human-readable condition for each."""
    from app.db.models import Alert
    from app.models.alert_schemas import describe_condition
    from app.services.alert_access import accessible_alerts_filter

    filters: list[Any] = [accessible_alerts_filter(user.id)]
    workflow_id = _coerce_uuid(args.get("workflow_id"))
    if workflow_id is not None:
        filters.append(Alert.workflow_id == workflow_id)
    if args.get("alert_type"):
        filters.append(Alert.alert_type == args["alert_type"])
    if args.get("state"):
        filters.append(Alert.state == args["state"])

    result = await db.execute(select(Alert).where(*filters).order_by(Alert.created_at.desc()))
    alerts = list(result.scalars().all())

    return {
        "count": len(alerts),
        "alerts": [
            {
                "id": str(a.id),
                "name": a.name,
                "alert_type": a.alert_type,
                "scope": a.scope,
                "workflow_id": str(a.workflow_id) if a.workflow_id else None,
                "condition": describe_condition(a.alert_type, a.config),
                "enabled": a.enabled,
                "state": a.state,
                "last_triggered_at": a.last_triggered_at.isoformat()
                if a.last_triggered_at
                else None,
                "last_observed_value": a.last_observed_value,
                **_alert_measures(a.alert_type),
            }
            for a in alerts
        ],
    }


async def handle_get_alert_detail(db: AsyncSession, user: Any, args: dict) -> dict:
    """Full configuration of one alert, plus a 7-day firing count."""
    from datetime import timedelta

    from app.db.models import Alert, AlertEvent
    from app.models.alert_schemas import describe_condition
    from app.services.alert_access import accessible_alerts_filter

    alert_id = _coerce_uuid(args.get("alert_id"))
    if alert_id is None:
        return {"error": "alert_id is required"}

    result = await db.execute(
        select(Alert).where(Alert.id == alert_id, accessible_alerts_filter(user.id))
    )
    alert = result.scalar_one_or_none()
    if alert is None:
        return {"error": "Alert not found"}

    since = datetime.now(timezone.utc) - timedelta(days=7)
    count_result = await db.execute(
        select(func.count())
        .select_from(AlertEvent)
        .where(AlertEvent.alert_id == alert_id, AlertEvent.triggered_at >= since)
    )

    return {
        "id": str(alert.id),
        "name": alert.name,
        "description": alert.description,
        "alert_type": alert.alert_type,
        "scope": alert.scope,
        "workflow_id": str(alert.workflow_id) if alert.workflow_id else None,
        "condition": describe_condition(alert.alert_type, alert.config),
        "config": alert.config,
        "enabled": alert.enabled,
        "state": alert.state,
        "renotify_mode": alert.renotify_mode,
        "cooldown_minutes": alert.cooldown_minutes,
        "notify_workflow_id": str(alert.notify_workflow_id) if alert.notify_workflow_id else None,
        "last_triggered_at": alert.last_triggered_at.isoformat()
        if alert.last_triggered_at
        else None,
        "last_observed_value": alert.last_observed_value,
        **_alert_measures(alert.alert_type),
        "firings_last_7_days": int(count_result.scalar() or 0),
    }


async def handle_get_alert_events(db: AsyncSession, user: Any, args: dict) -> dict:
    """Why and when alerts fired.

    The stored ``context`` is returned verbatim: it is a snapshot of the window at
    firing time. Recomputing it now would give a different answer, because the
    window has passed.
    """
    from datetime import timedelta

    from app.db.models import Alert, AlertEvent
    from app.services.alert_access import accessible_alerts_filter

    filters: list[Any] = [accessible_alerts_filter(user.id)]
    alert_id = _coerce_uuid(args.get("alert_id"))
    if alert_id is not None:
        filters.append(AlertEvent.alert_id == alert_id)

    time_range = args.get("time_range") or "7d"
    if time_range != "all":
        hours = {"24h": 24, "7d": 24 * 7, "30d": 24 * 30}.get(time_range, 24 * 7)
        filters.append(
            AlertEvent.triggered_at >= datetime.now(timezone.utc) - timedelta(hours=hours)
        )

    limit = min(int(args.get("limit") or 20), 50)

    result = await db.execute(
        select(AlertEvent, Alert.name, Alert.alert_type)
        .join(Alert, Alert.id == AlertEvent.alert_id)
        .where(*filters)
        .order_by(AlertEvent.triggered_at.desc())
        .limit(limit)
    )
    rows = list(result.all())

    return {
        "count": len(rows),
        "time_range": time_range,
        "events": [
            {
                "id": str(event.id),
                "alert_id": str(event.alert_id),
                "alert_name": alert_name,
                "alert_type": alert_type,
                "triggered_at": event.triggered_at.isoformat() if event.triggered_at else None,
                "observed_value": event.observed_value,
                **_alert_measures(alert_type),
                "threshold_value": event.threshold_value,
                "window_start": event.window_start.isoformat() if event.window_start else None,
                "window_end": event.window_end.isoformat() if event.window_end else None,
                "context": event.context,
                "notify_status": event.notify_status,
            }
            for event, alert_name, alert_type in rows
        ],
    }


def _coerce_uuid(value: Any) -> uuid.UUID | None:
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError):
        return None


async def get_credential_for_user(
    credential_id: uuid.UUID,
    user: User,
    db: AsyncSession,
) -> Credential | None:
    return await get_accessible_credential(db, credential_id, user.id)


MAX_CHAT_TABLE_COLUMNS = 50


async def list_data_tables_for_chat(db: AsyncSession, user_id: uuid.UUID) -> dict:
    """Tables the user can use, with their columns and access; never rows."""
    return list_data_tables_payload(await load_data_table_catalog(db, user_id))


def _chat_table_columns(raw: object) -> list[DataTableColumnDef]:
    """Validate create_data_table's `columns`, raising ValueError with a reason to show."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("At least one column is required")
    if len(raw) > MAX_CHAT_TABLE_COLUMNS:
        raise ValueError(f"A table can have at most {MAX_CHAT_TABLE_COLUMNS} columns here")
    columns: list[DataTableColumnDef] = []
    seen: set[str] = set()
    for order, item in enumerate(raw):
        if not isinstance(item, dict):
            raise ValueError("Each column must be an object with a name and a type")
        name = str(item.get("name") or "").strip()
        column_type = str(item.get("type") or "string").strip().lower()
        if not name:
            raise ValueError("Each column needs a name")
        if name.lower() in seen:
            raise ValueError(f"Duplicate column name: {name}")
        if column_type not in COLUMN_TYPES:
            raise ValueError(
                f"Unknown column type for {name}: {column_type}. "
                "Use string, number, boolean, date or json"
            )
        seen.add(name.lower())
        columns.append(
            DataTableColumnDef(
                name=name,
                type=column_type,
                required=bool(item.get("required", False)),
                unique=bool(item.get("unique", False)),
                order=order,
            )
        )
    return columns


async def create_data_table_for_chat(
    db: AsyncSession,
    user: User,
    *,
    name: object,
    description: object,
    columns: object,
) -> dict:
    """Create a table owned by the user through the DataTable router.

    The router owns name uniqueness, column ids and the audit line, so the chat and the
    DataTable tab create tables the same way.
    """
    clean_name = str(name or "").strip()
    if not clean_name:
        return {"error": "Table name is required"}
    try:
        payload = DataTableCreate(
            name=clean_name,
            description=(description.strip() or None) if isinstance(description, str) else None,
            columns=_chat_table_columns(columns),
        )
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ()))
        message = str(first.get("msg") or "Invalid table")
        return {"error": f"{location}: {message}" if location else message}
    except ValueError as exc:
        return {"error": str(exc)}
    try:
        table = await create_data_table_route(payload, current_user=user, db=db)
    except HTTPException as exc:
        return {"error": str(exc.detail)}
    created = CatalogDataTable(
        table.id, table.name, table.description, "owner", None, catalog_columns(table.columns)
    )
    return {"created": True, "table": table_summary(created)}


def get_openai_client(
    credential_type: CredentialType,
    config: dict,
    *,
    session_id: str | None = None,
) -> tuple[OpenAI, str]:
    """Build an OpenAI client and provider label for the given credential type."""
    return _client_for_endpoint(
        credential_type,
        config.get("api_key"),
        llm_base_url(credential_type, config),
        session_id=session_id,
    )


def _client_for_endpoint(
    credential_type: CredentialType,
    api_key: str | None,
    base_url: str | None,
    *,
    session_id: str | None = None,
) -> tuple[OpenAI, str]:
    """The client for a credential whose base URL `llm_base_url` already resolved."""
    if credential_type == CredentialType.google:
        return create_google_client(
            api_key=api_key, base_url=base_url, session_id=session_id
        ), "Google"

    if credential_type == CredentialType.custom:
        base_url = (base_url or "").rstrip("/")
        if not base_url.endswith("/v1"):
            base_url = base_url + "/v1"
        try:
            return create_guarded_openai_client(
                api_key=api_key,
                base_url=base_url,
                subject="AI assistant credential base URL",
                session_id=session_id,
            ), "Custom"
        except SsrfBlockedError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return create_openai_client(api_key=api_key, session_id=session_id), "OpenAI"


def resolve_model_binding(
    credential: Credential,
    config: dict,
    model: str,
    *,
    session_id: str | None = None,
    trace_context: LLMTraceContext | None = None,
    system_prompt: str | None = None,
    message: str | None = None,
    consult_router: bool = True,
) -> tuple[OpenAI, str, str, LLMTraceContext | None]:
    """Bind the client, provider, model and trace context for one assistant request.

    The assistant builds its own client instead of going through `LLMService`, so
    routing has to happen here too; without it a Model Router credential would reach
    `get_openai_client` with no API key. The returned model and trace context describe
    what actually ran, which is what keeps Traces honest for the Chat surface.
    """
    # Checked before reading id/name so an ordinary credential takes the exact path it
    # took before routing existed.
    if credential.type != CredentialType.model_router:
        client, provider = get_openai_client(credential.type, config, session_id=session_id)
        return client, provider, model, trace_context

    router = build_router_for_credential(
        credential_id=str(credential.id),
        credential_name=credential.name,
        credential_type=credential.type.value,
        config=config,
        trace_context=trace_context,
    )
    if router is None:
        client, provider = get_openai_client(credential.type, config, session_id=session_id)
        return client, provider, model, trace_context

    if consult_router:
        decision = router.route(
            system_instruction=system_prompt,
            message=message,
            tool_names=None,
        )
    else:
        # Callers that only need a client shape, such as a context-window estimate,
        # must not spend a decision call. The fallback option stands in for the run.
        decision = RouteDecision(option=router.config.default_option or router.config.options[0])
    option = decision.option
    bound = load_option_credential(option)
    client, provider = _client_for_endpoint(
        CredentialType(bound.credential_type),
        bound.api_key,
        bound.base_url,
        session_id=session_id,
    )
    routed_context = trace_context
    if trace_context is not None:
        routed_context = replace(
            trace_context,
            credential_id=bound.credential_uuid,
            router_credential_id=credential.id,
            router_label=credential.name,
            # Carried on the context so the assistant's own trace shows routing in
            # Duration Breakdown and Steps without changing every stream signature.
            model_routing={
                "routerLabel": credential.name,
                "routerCredentialId": str(credential.id),
                "decisionModel": router.config.decision_model,
                "decisionTotalMs": decision.decision_ms,
                "calls": [
                    {
                        "turn": 1,
                        "model": option.model,
                        "option": option.label,
                        "credentialName": bound.credential_name,
                        "fallback": decision.fallback,
                        "error": decision.error,
                        "decisionMs": decision.decision_ms,
                        "decisionTraceId": decision.trace_id,
                        "reused": decision.reused,
                        **decision.token_fields(),
                    }
                ],
            },
        )
    return client, provider, option.model, routed_context


async def get_workflows_for_user_with_inputs(
    db: AsyncSession, user_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Return list of workflows with id, name, description, input_fields, output_node for dashboard chat."""
    team_shared_ids = (
        select(WorkflowTeamShare.workflow_id)
        .join(TeamMember, TeamMember.team_id == WorkflowTeamShare.team_id)
        .where(TeamMember.user_id == user_id)
    )
    result = await db.execute(
        select(Workflow)
        .where(
            # The workflow of a one-time run belongs to that run alone.
            Workflow.kind != TEMPORARY_WORKFLOW_KIND,
            or_(
                Workflow.owner_id == user_id,
                Workflow.id.in_(explicit_workflow_share_ids(user_id)),
                Workflow.id.in_(team_shared_ids),
            ),
        )
        .order_by(Workflow.updated_at.desc())
    )
    workflows = result.scalars().all()
    out: list[dict[str, Any]] = []
    for w in workflows:
        input_fields = extract_input_fields_from_workflow(w)
        output_node = extract_output_node_from_workflow(w)
        out.append(
            {
                "id": str(w.id),
                "name": w.name,
                "description": w.description,
                "input_fields": [f.model_dump(by_alias=True) for f in input_fields],
                "output_node": output_node.model_dump() if output_node else None,
                # Which copy is the user's own and current; the prompt's list leaves these out.
                "kind": w.kind,
                "owned": w.owner_id == user_id,
                "created_at": w.created_at.isoformat() if w.created_at else None,
                "updated_at": w.updated_at.isoformat() if w.updated_at else None,
            }
        )
    return out


def _format_workflows_for_prompt(workflows: list[dict[str, Any]]) -> str:
    """Format workflow list for injection into dashboard chat system prompt."""
    if not workflows:
        return ""
    lines: list[str] = []
    for w in workflows:
        name = w.get("name") or "Unnamed"
        w_id = w.get("id") or ""
        desc = w.get("description") or ""
        inputs = w.get("input_fields") or []
        input_keys = [f.get("key") or f.get("name", "") for f in inputs if isinstance(f, dict)]
        parts = [f"- {name!r} (id: {w_id})"]
        if desc:
            parts.append(f"  description: {desc}")
        if input_keys:
            parts.append(f"  inputs: {input_keys}")
        lines.append(" ".join(parts))
    return "\n".join(lines)


_WORKFLOW_JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)

_PLACEHOLDER_CREDENTIAL_PATTERNS = (
    "YOUR_CREDENTIAL_ID",
    "credential-uuid",
    "llm-credential-uuid",
    "slack-credential-uuid",
    "telegram-credential-uuid",
    "imap-credential-uuid",
    "smtp-credential-uuid",
    "redis-credential-uuid",
    "grist-credential-uuid",
    "rabbitmq-credential-uuid",
    "flaresolverr-cred-id",
    "openai-cred-id",
    "google-drive-credential-uuid",
)


def _parse_json_object(raw: str) -> dict[str, Any] | None:
    """Parse a JSON object, accepting one common LLM error: trailing commas."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        try:
            parsed = json.loads(re.sub(r",(\s*[}\]])", r"\1", raw))
        except json.JSONDecodeError:
            return None
    return parsed if isinstance(parsed, dict) else None


def _clean_generated_workflow_text(value: object, fallback: str, max_length: int) -> str:
    cleaned = " ".join(str(value or "").split()).strip()
    if not cleaned:
        cleaned = fallback
    return cleaned[:max_length].rstrip() or fallback


def _fallback_generated_workflow_name(goal: str) -> str:
    cleaned = " ".join(goal.replace("\n", " ").split()).strip("\"'` ")
    if not cleaned:
        return "Generated Workflow"
    if len(cleaned) > 60:
        word_boundary = cleaned.find(" ", 60)
        cleaned = cleaned[: word_boundary if word_boundary != -1 else 60]
    return cleaned.rstrip(".,:;!?") or "Generated Workflow"


_MAX_EMBEDDED_JSON_ATTEMPTS = 200


def _embedded_json_objects(content: str) -> Iterator[dict[str, Any]]:
    """JSON objects inside prose, for answers that explain around an unfenced workflow."""
    decoder = json.JSONDecoder()
    start = content.find("{")
    attempts = 0
    while start != -1 and attempts < _MAX_EMBEDDED_JSON_ATTEMPTS:
        attempts += 1
        try:
            parsed, end = decoder.raw_decode(content, start)
        except json.JSONDecodeError:
            start = content.find("{", start + 1)
            continue
        if isinstance(parsed, dict):
            yield parsed
        start = content.find("{", end)


def _extract_generated_workflow_config(content: str, goal: str) -> dict[str, Any]:
    """Extract a generated workflow JSON object with name, description, nodes, and edges."""
    candidates: list[str | dict[str, Any]] = [
        match.group(1).strip() for match in _WORKFLOW_JSON_BLOCK_PATTERN.finditer(content)
    ]
    candidates.append(content.strip())
    candidates.extend(_embedded_json_objects(content))

    for candidate in candidates:
        parsed = candidate if isinstance(candidate, dict) else _parse_json_object(candidate)
        if parsed is None:
            continue
        workflow_obj = (
            parsed.get("workflow") if isinstance(parsed.get("workflow"), dict) else parsed
        )
        nodes = workflow_obj.get("nodes") if isinstance(workflow_obj, dict) else None
        if not isinstance(nodes, list):
            continue
        edges = workflow_obj.get("edges") if isinstance(workflow_obj.get("edges"), list) else []
        name = _clean_generated_workflow_text(
            workflow_obj.get("name"),
            _fallback_generated_workflow_name(goal),
            255,
        )
        description = _clean_generated_workflow_text(
            workflow_obj.get("description"),
            f"Generated from chat request: {goal}",
            1000,
        )
        return {
            "name": name,
            "description": description,
            "nodes": nodes,
            "edges": edges,
        }

    raise ValueError("AI Builder did not return a valid workflow JSON object")


def _normalize_agent_tool_parameters(nodes: list[dict[str, Any]]) -> None:
    """Normalize agent tool parameter objects to JSON strings, matching the editor importer."""
    for node in nodes:
        data = node.get("data")
        if not isinstance(data, dict):
            continue
        tools = data.get("tools")
        if not isinstance(tools, list):
            continue
        for tool in tools:
            if not isinstance(tool, dict):
                continue
            params = tool.get("parameters")
            if isinstance(params, dict):
                tool["parameters"] = json.dumps(params)


def _is_placeholder_or_unowned_credential_id(
    credential_id: object,
    accessible_credential_ids: set[str],
) -> bool:
    if not isinstance(credential_id, str) or not credential_id.strip():
        return True
    lower = credential_id.strip().lower()
    if any(pattern.lower() in lower for pattern in _PLACEHOLDER_CREDENTIAL_PATTERNS):
        return True
    try:
        normalized = str(uuid.UUID(credential_id))
    except ValueError:
        return True
    return normalized not in accessible_credential_ids


def _selected_llm_credential_id(credential: Credential, accessible_credential_ids: set[str]) -> str:
    """The chat's own model credential when the user can use it on nodes, else ""."""
    if credential.type not in LLM_CREDENTIAL_TYPES:
        return ""
    if str(credential.id) not in accessible_credential_ids:
        return ""
    return str(credential.id)


def _clear_unowned_credential_field(
    data: dict[str, Any], field_name: str, accessible_ids: set[str], old_value: object = None
) -> None:
    """Clear a credential the user cannot use, unless the field already held that exact value."""
    value = data.get(field_name)
    if not value or (old_value and value == old_value):
        return
    if _is_placeholder_or_unowned_credential_id(value, accessible_ids):
        data[field_name] = ""


def _fill_model_credential(
    data: dict[str, Any],
    old_data: dict[str, Any],
    accessible_ids: set[str],
    selected_credential_id: str,
    selected_model: str,
) -> None:
    """Keep the model credential an edited node had; give a new or empty one the chat's own."""
    old_credential_id = old_data.get("credentialId")
    credential_id = data.get("credentialId")
    if old_credential_id and credential_id == old_credential_id:
        if not str(data.get("model") or "").strip():
            data["model"] = old_data.get("model") or ""
        return
    if not _is_placeholder_or_unowned_credential_id(credential_id, accessible_ids):
        if selected_credential_id and not str(data.get("model") or "").strip():
            data["model"] = selected_model
        return
    # A model written next to a placeholder was never paired with a real credential.
    if old_credential_id:
        data["credentialId"] = old_credential_id
        data["model"] = old_data.get("model") or ""
        return
    data["credentialId"] = selected_credential_id
    if selected_credential_id:
        data["model"] = selected_model


def _sanitize_generated_workflow_nodes(
    nodes: list[dict[str, Any]],
    *,
    accessible_credential_ids: set[str],
    selected_credential: Credential,
    selected_model: str,
    previous_nodes: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Clear unsafe generated LLM credentials and fill LLM nodes from the selected credential.

    `accessible_credential_ids` holds the credentials the user owns or was shared, and is the
    only source of a new id on a node. A field of a node that already existed in
    `previous_nodes` may keep the exact value it had, even one this user cannot read (a
    collaborator editing the owner's workflow); that value never moves to another field or
    node. Integration credential fields go through `apply_generated_credentials` instead.
    """
    selected_llm_credential_id = _selected_llm_credential_id(
        selected_credential, accessible_credential_ids
    )
    previous = [node for node in previous_nodes or [] if isinstance(node, dict)]
    sanitized = copy.deepcopy(nodes)
    for node in sanitized:
        if not isinstance(node, dict):
            continue
        node_type = str(node.get("type") or "")
        data = node.get("data")
        if not isinstance(data, dict):
            continue
        before = previous_node_version(node, previous)
        old_data = before.get("data") if before is not None else None
        old_data = old_data if isinstance(old_data, dict) else {}

        if node_type in {"llm", "agent"}:
            _fill_model_credential(
                data,
                old_data,
                accessible_credential_ids,
                selected_llm_credential_id,
                selected_model,
            )
            for field_name, model_field in (
                ("fallbackCredentialId", "fallbackModel"),
                ("guardrailCredentialId", "guardrailModel"),
            ):
                _clear_unowned_credential_field(
                    data, field_name, accessible_credential_ids, old_data.get(field_name)
                )
                if not data.get(field_name):
                    data[model_field] = ""

        if node_type == "playwright":
            _clear_unowned_credential_field(
                data, "credentialId", accessible_credential_ids, old_data.get("credentialId")
            )
            for steps_field in ("playwrightSteps", "playwrightAuthFallbackSteps"):
                steps = data.get(steps_field)
                if not isinstance(steps, list):
                    continue
                old_steps = old_data.get(steps_field)
                old_steps = old_steps if isinstance(old_steps, list) else []
                for index, step in enumerate(steps):
                    if not isinstance(step, dict):
                        continue
                    if step.get("action") != "aiStep":
                        continue
                    old_step = old_steps[index] if index < len(old_steps) else None
                    old_step_credential = (
                        old_step.get("credentialId") if isinstance(old_step, dict) else None
                    )
                    _clear_unowned_credential_field(
                        step, "credentialId", accessible_credential_ids, old_step_credential
                    )
                    if not step.get("credentialId"):
                        step["model"] = ""

    _normalize_agent_tool_parameters(sanitized)
    return sanitized


async def _load_installed_plugins(db: AsyncSession) -> list[dict]:
    """Return enabled plugins for assistant-prompt injection (empty when off)."""
    from app.config import settings
    from app.db.models import Plugin
    from app.models.plugin_schemas import PluginManifest

    if not settings.plugins_enabled:
        return []
    rows = (await db.execute(select(Plugin).where(Plugin.enabled.is_(True)))).scalars().all()
    result: list[dict] = []
    for plugin in rows:
        manifest = PluginManifest.model_validate(plugin.manifest)
        for node in manifest.resolved_nodes():
            result.append(
                {
                    "id": plugin.plugin_id,
                    "node_key": node.key,
                    "name": node.name,
                    "kind": node.kind,
                    "description": node.description,
                    "dsl_hint": node.dsl_hint,
                    "fields": [field.model_dump() for field in node.fields],
                }
            )
    return result


def _build_workflow_builder_user_message(
    goal: str,
    inputs: dict[str, Any],
    attachment: FileAttachment | None,
    credential_choices: list[CredentialChoice] | None = None,
    data_table_choices_text: str = "",
) -> str:
    parts = [
        "Create a complete Heym workflow for this dashboard chat request.",
        "Use only Heym DSL capabilities and the AI Builder DSL generator; do not propose alternative platforms, external app/server setups, or custom scripts outside Heym.",
        "Return exactly one fenced ```json code block with an object containing name, description, nodes, and edges.",
        "Generate a concise English workflow name and description.",
        "The workflow will be saved but not run automatically; the user runs it manually.",
        "If runtime values are needed, expose them as input nodes with clear field keys.",
        "For workflows about third-party platform releases, changelogs, features, news, docs, pricing, or other current web information, do not hardcode guessed source URLs. Build discovery into the workflow with search/load/crawl/fetch/http/agent steps that find official release or changelog sources before monitoring or notifying.",
        "",
        f"User request:\n{goal}",
    ]
    if inputs:
        parts.append("\nInputs the user provided:\n" + json.dumps(inputs, default=str))
    if attachment is not None:
        parts.append(
            "\nAn attachment is available. "
            f"Name: {attachment.name}. Kind: {attachment.kind}. "
            "Use an input field suitable for this attachment if the workflow needs it."
        )
    choices_text = format_credential_choices(credential_choices or [])
    if choices_text:
        parts.append("\n" + choices_text)
    if data_table_choices_text:
        parts.append("\n" + data_table_choices_text)
    return "\n".join(parts)


def _build_workflow_editor_user_message(
    workflow: Workflow,
    instructions: str,
    inputs: dict[str, Any],
    attachment: FileAttachment | None,
    credential_choices: list[CredentialChoice] | None = None,
    data_table_choices_text: str = "",
) -> str:
    current_workflow = {
        "id": str(workflow.id),
        "name": workflow.name,
        "description": workflow.description or "",
        "nodes": without_record_data(workflow.nodes or []),
        "edges": workflow.edges or [],
    }
    parts = [
        "Edit the existing Heym workflow below according to the user's feedback.",
        "Use only Heym DSL capabilities and the AI Builder DSL generator; do not propose alternative platforms, external app/server setups, or custom scripts outside Heym.",
        'Return one fenced ```json code block holding {"changes": [...]}, a list of change blocks. This overrides the rule above to return the complete workflow. Only when most of the workflow changes, return the complete workflow object with name, description, nodes and edges instead.',
        CHANGE_BLOCK_RULES,
        "Update the workflow name, description, and node labels so they match the revised workflow behavior.",
        "Preserve node ids, credentials, models, skills, and settings unless the user explicitly asks to change them.",
        "Do not create a separate workflow. The change applies to this same saved workflow.",
        "",
        "Current workflow:",
        json.dumps(current_workflow, ensure_ascii=False, default=str),
        "",
        f"User edit request:\n{instructions}",
    ]
    if inputs:
        parts.append("\nInputs the user provided:\n" + json.dumps(inputs, default=str))
    if attachment is not None:
        parts.append(
            "\nAn attachment is available. "
            f"Name: {attachment.name}. Kind: {attachment.kind}. "
            "Use an input field suitable for this attachment if the workflow needs it."
        )
    choices_text = format_credential_choices(credential_choices or [])
    if choices_text:
        parts.append("\n" + choices_text)
    if data_table_choices_text:
        parts.append("\n" + data_table_choices_text)
    return "\n".join(parts)


def _build_saved_workflow_payload(
    workflow: Workflow,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    input_fields: list[Any],
    run_inputs: dict[str, Any],
    execution_payload: Any = None,
    *,
    status_value: str,
    extra: dict[str, Any] | None = None,
) -> str:
    payload: dict[str, Any] = {
        "status": status_value,
        "workflow_id": str(workflow.id),
        "workflow_name": workflow.name,
        "workflow_description": workflow.description,
        "workflow_url": f"/workflows/{workflow.id}",
        "workflow_link_markdown": (
            f'[Open "{workflow.name}" in a new tab](/workflows/{workflow.id})'
        ),
        "workflow_preview": {
            "id": str(workflow.id),
            "name": workflow.name,
            "description": workflow.description,
            "url": f"/workflows/{workflow.id}",
            "nodes": without_record_data(nodes),
            "edges": edges,
        },
        "input_fields": [field.model_dump(by_alias=True) for field in input_fields],
        "run_inputs": run_inputs,
    }
    if execution_payload is not None:
        payload["execution"] = execution_payload
    if extra:
        payload.update(extra)
    return json.dumps(payload, default=str)


def _builder_credential_mode(turn_mode: CredentialPromptMode) -> CredentialPromptMode:
    """The builder inside a chat tool never asks: it applies choices, or uses none on MCP."""
    if turn_mode is CredentialPromptMode.OFF:
        return CredentialPromptMode.OFF
    return CredentialPromptMode.APPLY_CHOICES


def _unassigned_credentials_extra(
    result: CredentialPassResult, builder_mode: CredentialPromptMode
) -> dict[str, Any] | None:
    if builder_mode is not CredentialPromptMode.OFF:
        return None
    return credentials_to_assign_payload(result.needs) or None


def _saved_workflow_extra(
    credential_pass: CredentialPassResult,
    builder_mode: CredentialPromptMode,
    table_pass: DataTablePassResult,
) -> dict[str, Any] | None:
    extra = {
        **(_unassigned_credentials_extra(credential_pass, builder_mode) or {}),
        **data_table_warnings_payload(table_pass.warnings),
    }
    return extra or None


def _report_workflow_draft(progress: ToolProgress | None) -> Callable[[str], None] | None:
    """Tell `progress` which workflow and nodes the AI Builder has written so far."""
    if progress is None:
        return None
    target = progress

    def report(text: str) -> None:
        target.message = workflow_draft_message(text)

    return report


async def create_and_run_generated_workflow_tool(
    *,
    db: AsyncSession,
    user: User,
    client: OpenAI,
    model: str,
    selected_credential: Credential,
    selected_model: str,
    goal: str,
    inputs: dict[str, Any],
    available_workflows: list[dict[str, Any]],
    public_base_url: str,
    attachment: FileAttachment | None = None,
    cancel_event: Event | None = None,
    credential_choices: list[CredentialChoice] | None = None,
    credential_mode: CredentialPromptMode = CredentialPromptMode.ASK_AND_CREATE,
    data_table_choices: list[DataTableChoice] | None = None,
    progress: ToolProgress | None = None,
    team_id: uuid.UUID | None = None,
) -> str:
    """Generate a workflow with the AI Builder prompt and save it (no execution).

    With `team_id`, the team of the conversation, the workflow starts shared with that team.
    """
    if cancel_event is not None and cancel_event.is_set():
        return json.dumps({"status": "cancelled", "error": "Execution cancelled"})

    try:
        node_templates = await template_service.list_node_templates(db, user, None)
        node_template_payload = [
            {
                "id": str(t.id),
                "name": t.name,
                "description": t.description,
                "tags": list(t.tags or []),
                "node_type": t.node_type,
                "node_data": dict(t.node_data or {}),
            }
            for t in node_templates
        ]
        catalog = await load_credential_catalog(db, user.id)
        table_catalog = await load_data_table_catalog(db, user.id)
        builder_mode = _builder_credential_mode(credential_mode)
        choices = [] if builder_mode is CredentialPromptMode.OFF else list(credential_choices or [])
        table_choices = list(data_table_choices or [])
        system_prompt = build_assistant_prompt(
            None,
            available_workflows,
            user.user_rules,
            available_node_templates=node_template_payload,
            installed_plugins=await _load_installed_plugins(db),
            credentials_prompt=format_credentials_prompt(catalog, builder_mode),
            data_tables_prompt=format_data_tables_prompt(
                table_catalog, DataTablePromptMode.APPLY_CHOICES
            ),
        )
        builder_messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": _build_workflow_builder_user_message(
                    goal,
                    inputs,
                    attachment,
                    choices,
                    format_data_table_choices(table_choices, table_catalog),
                ),
            },
        ]
        builder_kwargs: dict[str, Any] = {
            "model": model,
            "messages": builder_messages,
            "stream": False,
        }
        if not is_reasoning_model(model):
            builder_kwargs["temperature"] = WORKFLOW_BUILDER_TEMPERATURE
        builder_response = await complete_round(
            client, cancel_event, on_text=_report_workflow_draft(progress), **builder_kwargs
        )
        if builder_response is None:
            return json.dumps({"status": "cancelled", "error": "Execution cancelled"})
        builder_choice = builder_response.choices[0] if builder_response.choices else None
        builder_content = builder_choice.message.content if builder_choice else ""
        workflow_config = _extract_generated_workflow_config(builder_content or "", goal)

        nodes = _sanitize_generated_workflow_nodes(
            workflow_config["nodes"],
            accessible_credential_ids=await load_accessible_credential_ids(db, user.id),
            selected_credential=selected_credential,
            selected_model=selected_model,
        )
        credential_pass = apply_generated_credentials(
            nodes, catalog=catalog, choices=choices, previous_nodes=None, mode=builder_mode
        )
        if credential_pass.needs and builder_mode is not CredentialPromptMode.OFF:
            return json.dumps(requires_credentials_payload(credential_pass.needs))
        table_pass = apply_generated_data_tables(
            credential_pass.nodes,
            catalog=table_catalog,
            choices=table_choices,
            previous_nodes=None,
        )
        if table_pass.needs:
            return json.dumps(requires_data_table_payload(table_pass.needs))
        nodes = table_pass.nodes
        edges = workflow_config["edges"]
        workflow = Workflow(
            id=uuid.uuid4(),
            name=workflow_config["name"],
            description=workflow_config["description"],
            owner_id=user.id,
            nodes=nodes,
            edges=edges,
        )
        db.add(workflow)
        await db.flush()
        team = await share_new_workflow(db, user, workflow, team_id)

        run_inputs = dict(inputs or {})
        input_fields = extract_input_fields_from_workflow(workflow)
        if attachment is not None:
            field_keys = [field.key for field in input_fields]
            inject_key = _find_injection_field(field_keys, attachment.kind)
            if inject_key:
                run_inputs[inject_key] = attachment.content
        if not run_inputs and input_fields:
            run_inputs[input_fields[0].key] = goal

        return _build_saved_workflow_payload(
            workflow,
            nodes,
            edges,
            input_fields,
            run_inputs,
            None,
            status_value="created",
            extra={
                **(_saved_workflow_extra(credential_pass, builder_mode, table_pass) or {}),
                **report_workflow_share(user, workflow, team),
            },
        )
    except Exception as exc:
        logger.exception("Dashboard chat create_workflow failed")
        return json.dumps({"status": "error", "error": str(exc)})


async def edit_and_run_generated_workflow_tool(
    *,
    db: AsyncSession,
    user: User,
    client: OpenAI,
    model: str,
    selected_credential: Credential,
    selected_model: str,
    workflow_id: str,
    instructions: str,
    inputs: dict[str, Any],
    available_workflows: list[dict[str, Any]],
    public_base_url: str,
    attachment: FileAttachment | None = None,
    cancel_event: Event | None = None,
    credential_choices: list[CredentialChoice] | None = None,
    credential_mode: CredentialPromptMode = CredentialPromptMode.ASK_AND_CREATE,
    data_table_choices: list[DataTableChoice] | None = None,
    progress: ToolProgress | None = None,
) -> str:
    """Edit a saved workflow with the AI Builder prompt and save it (no execution)."""
    if cancel_event is not None and cancel_event.is_set():
        return json.dumps({"status": "cancelled", "error": "Execution cancelled"})

    try:
        try:
            workflow_uuid = uuid.UUID(workflow_id)
        except ValueError:
            return json.dumps({"status": "error", "error": "Invalid workflow_id"})

        workflow = await get_workflow_for_user(db, workflow_uuid, user.id)
        if workflow is None:
            return json.dumps({"status": "error", "error": "Workflow not found or no access"})
        if not await user_can_write_workflow(db, workflow, user.id):
            return json.dumps(
                {"status": "error", "error": "You have read-only access to this workflow"}
            )

        node_templates = await template_service.list_node_templates(db, user, None)
        node_template_payload = [
            {
                "id": str(t.id),
                "name": t.name,
                "description": t.description,
                "tags": list(t.tags or []),
                "node_type": t.node_type,
                "node_data": dict(t.node_data or {}),
            }
            for t in node_templates
        ]
        current_workflow = {
            "id": str(workflow.id),
            "name": workflow.name,
            "description": workflow.description,
            "nodes": workflow.nodes or [],
            "edges": workflow.edges or [],
        }
        old_nodes = copy.deepcopy(workflow.nodes or [])
        old_edges = copy.deepcopy(workflow.edges or [])
        catalog = await load_credential_catalog(db, user.id)
        table_catalog = await load_data_table_catalog(db, user.id)
        builder_mode = _builder_credential_mode(credential_mode)
        choices = [] if builder_mode is CredentialPromptMode.OFF else list(credential_choices or [])
        table_choices = list(data_table_choices or [])
        system_prompt = build_assistant_prompt(
            current_workflow,
            available_workflows,
            user.user_rules,
            available_node_templates=node_template_payload,
            installed_plugins=await _load_installed_plugins(db),
            credentials_prompt=format_credentials_prompt(catalog, builder_mode),
            data_tables_prompt=format_data_tables_prompt(
                table_catalog, DataTablePromptMode.APPLY_CHOICES
            ),
        )
        builder_messages = [
            {"role": "system", "content": system_prompt},
            {
                "role": "user",
                "content": _build_workflow_editor_user_message(
                    workflow,
                    instructions,
                    inputs,
                    attachment,
                    choices,
                    format_data_table_choices(table_choices, table_catalog),
                ),
            },
        ]
        builder_kwargs: dict[str, Any] = {
            "model": model,
            "messages": builder_messages,
            "stream": False,
        }
        if not is_reasoning_model(model):
            builder_kwargs["temperature"] = WORKFLOW_BUILDER_TEMPERATURE
        builder_response = await complete_round(
            client, cancel_event, on_text=_report_workflow_draft(progress), **builder_kwargs
        )
        if builder_response is None:
            return json.dumps({"status": "cancelled", "error": "Execution cancelled"})
        builder_choice = builder_response.choices[0] if builder_response.choices else None
        builder_content = builder_choice.message.content if builder_choice else ""
        patched: WorkflowPatchResult | None = None
        changes = changes_in(_embedded_json_objects(builder_content or ""))
        if changes:
            patched = apply_workflow_patch(
                name=workflow.name,
                description=workflow.description or "",
                nodes=old_nodes,
                edges=old_edges,
                changes=changes,
            )
            workflow_config = {
                "name": patched.name,
                "description": patched.description or None,
                "nodes": patched.nodes,
                "edges": patched.edges,
            }
        else:
            workflow_config = _extract_generated_workflow_config(
                builder_content or "", f"{workflow.name}: {instructions}"
            )

        nodes = _sanitize_generated_workflow_nodes(
            written_nodes(workflow_config["nodes"], patched),
            accessible_credential_ids=await load_accessible_credential_ids(db, user.id),
            selected_credential=selected_credential,
            selected_model=selected_model,
            previous_nodes=old_nodes,
        )
        credential_pass = apply_generated_credentials(
            nodes, catalog=catalog, choices=choices, previous_nodes=old_nodes, mode=builder_mode
        )
        if credential_pass.needs and builder_mode is not CredentialPromptMode.OFF:
            return json.dumps(requires_credentials_payload(credential_pass.needs))
        table_pass = apply_generated_data_tables(
            credential_pass.nodes,
            catalog=table_catalog,
            choices=table_choices,
            previous_nodes=old_nodes,
        )
        if table_pass.needs:
            return json.dumps(requires_data_table_payload(table_pass.needs))
        # Per-record checklists are written only by the dashboards' markdown-task endpoints.
        checked_nodes = (
            table_pass.nodes
            if patched is None
            else with_checked_nodes(workflow_config["nodes"], table_pass.nodes)
        )
        nodes = keep_stored_record_data(checked_nodes, old_nodes)
        edges = workflow_config["edges"]
        workflow.name = workflow_config["name"]
        workflow.description = workflow_config["description"]
        workflow.nodes = nodes
        workflow.edges = edges
        if old_nodes != nodes or old_edges != edges:
            await _record_chat_workflow_edit_version(
                db=db,
                workflow=workflow,
                user_id=user.id,
                old_nodes=old_nodes,
                old_edges=old_edges,
            )
        await db.flush()

        run_inputs = dict(inputs or {})
        input_fields = extract_input_fields_from_workflow(workflow)
        if attachment is not None:
            field_keys = [field.key for field in input_fields]
            inject_key = _find_injection_field(field_keys, attachment.kind)
            if inject_key:
                run_inputs[inject_key] = attachment.content
        if not run_inputs and input_fields:
            run_inputs[input_fields[0].key] = instructions

        return _build_saved_workflow_payload(
            workflow,
            nodes,
            edges,
            input_fields,
            run_inputs,
            None,
            status_value="edited",
            extra=_saved_workflow_extra(credential_pass, builder_mode, table_pass),
        )
    except Exception as exc:
        logger.exception("Dashboard chat edit_workflow failed")
        return json.dumps({"status": "error", "error": str(exc)})


async def _record_chat_workflow_edit_version(
    *,
    db: AsyncSession,
    workflow: Workflow,
    user_id: uuid.UUID,
    old_nodes: list[dict[str, Any]],
    old_edges: list[dict[str, Any]],
) -> int:
    """Store the pre-edit workflow snapshot so Chat edits appear in Edit History.

    Returns the snapshot's version number.
    """
    before = replace(
        WorkflowSnapshot.capture(workflow),
        nodes=copy.deepcopy(old_nodes),
        edges=copy.deepcopy(old_edges),
    )
    return await add_workflow_version(db, workflow, before, user_id)


_NO_UPLOAD_TRIGGER_NOTE = (
    "The sample file was not passed in: this workflow has no File Upload trigger. At run "
    "time a Code node's Files and an agent's file tools open only files uploaded to the "
    "workflow, so start it with a fileUploadTrigger and read `$<trigger label>.file.id`."
)


async def _feed_sample_file(
    db: AsyncSession,
    user_id: uuid.UUID,
    workflow: Workflow,
    file_id: uuid.UUID,
    public_base_url: str,
) -> tuple[list[dict], RunFileScope | None, dict[str, Any]]:
    """Hand a Chat file to the workflow's File Upload trigger, the way an upload arrives.

    The run may then open that one file besides the workflow's own; nothing else.
    """
    trigger = file_intake_service.find_file_upload_trigger(workflow.nodes or [])
    if trigger is None:
        return workflow.nodes, None, {"passed": False, "note": _NO_UPLOAD_TRIGGER_NOTE}
    found = await get_accessible_file(db, file_id, user_id)
    if found is None:
        return workflow.nodes, None, {"passed": False, "note": "The sample file is not available."}
    row = found.file
    payload = {
        "id": str(row.id),
        "name": row.filename,
        "mime": row.mime_type,
        "size": row.size_bytes,
        "download_url": f"{public_base_url.rstrip('/')}/api/files/{row.id}",
    }
    initial = {"file": payload, "uploaded_at": datetime.now(timezone.utc).isoformat()}
    nodes = file_intake_service.with_trigger_inputs(workflow.nodes, str(trigger["id"]), initial)
    label = str((trigger.get("data") or {}).get("label") or "trigger")
    note = {"passed": True, "trigger": label, "name": row.filename}
    return nodes, RunFileScope(file_ids=frozenset({row.id})), note


async def run_execute_workflow_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    workflow_id_str: str,
    inputs: dict[str, Any],
    public_base_url: str,
    cancel_event: Event | None = None,
    llm_session_id: str | None = None,
    trigger_source: str = "dashboard_chat",
    progress: ToolProgress | None = None,
    sample_file_id: uuid.UUID | None = None,
) -> str:
    """Execute a workflow and return JSON string result for tool. Raises no exception; errors are returned in the result.

    With `progress`, the running node is described while the run lasts. With
    `sample_file_id`, Chat hands that Drive file to the workflow's File Upload trigger.
    """
    if cancel_event is not None and cancel_event.is_set():
        return json.dumps({"status": "cancelled", "error": "Execution cancelled"})

    try:
        wid = uuid.UUID(workflow_id_str)
    except ValueError:
        return json.dumps({"status": "error", "error": "Invalid workflow_id"})

    workflow = await get_workflow_for_user(db, wid, user_id)
    if workflow is None:
        return json.dumps({"status": "error", "error": "Workflow not found or no access"})

    if not workflow.nodes:
        return json.dumps({"status": "error", "error": "Workflow has no nodes"})

    workflow_cache = await collect_referenced_workflows(db, workflow.nodes, actor_user_id=user_id)
    credentials_context = await get_credentials_context(db, user_id)
    global_variables_context = await get_global_variables_context(db, user_id)

    enriched_inputs = {
        "headers": {},
        "query": {},
        "body": inputs,
    }
    run_nodes, file_scope, sample_note = workflow.nodes, None, None
    if sample_file_id is not None:
        run_nodes, file_scope, sample_note = await _feed_sample_file(
            db, user_id, workflow, sample_file_id, public_base_url
        )

    try:
        run_kwargs: dict[str, Any] = {}
        watch: contextlib.AbstractContextManager[None] = contextlib.nullcontext()
        if progress is not None:
            execution_id = uuid.uuid4()
            run_kwargs["execution_id"] = str(execution_id)
            watch = watch_execution_nodes(workflow_id=workflow.id, execution_id=execution_id)
            progress.describe = lambda: running_node_message(execution_id, workflow)
        with watch:
            execution_result = await asyncio.to_thread(
                execute_workflow,
                workflow_id=workflow.id,
                nodes=run_nodes,
                edges=workflow.edges or [],
                inputs=enriched_inputs,
                workflow_cache=workflow_cache,
                test_run=False,
                credentials_context=credentials_context,
                global_variables_context=global_variables_context,
                trace_user_id=user_id,
                actor_user_id=user_id,
                cancel_event=cancel_event,
                llm_session_id=llm_session_id,
                file_scope=file_scope,
                **run_kwargs,
            )
        if progress is not None:
            progress.describe = None

        history_entry_id: str | None = None
        if execution_result.status == "pending":
            history_entry, _ = await persist_pending_execution(
                db=db,
                workflow=workflow,
                enriched_inputs=enriched_inputs,
                execution_result=execution_result,
                trigger_source=trigger_source,
                credentials_owner_id=user_id,
                trace_user_id=user_id,
                public_base_url=public_base_url,
            )
            history_entry.executed_by_user_id = user_id
            history_entry_id = str(history_entry.id)
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=workflow.id,
                owner_id=workflow.owner_id,
                workflow_name_snapshot=workflow.name,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                started_at=getattr(history_entry, "started_at", None),
            )
            execution_result.analytics_recorded = True
        else:
            history_id = uuid.uuid4()
            history_entry = ExecutionHistory(
                id=history_id,
                workflow_id=workflow.id,
                inputs=enriched_inputs,
                outputs=execution_result.outputs,
                node_results=execution_result.node_results,
                status=execution_result.status,
                execution_time_ms=execution_result.execution_time_ms,
                trigger_source=trigger_source,
                node_analytics_pending=pending_on_first_write(execution_result),
                executed_by_user_id=user_id,
            )
            db.add(history_entry)
            if execution_result.allow_downstream_pending:
                await db.commit()
                _spawn_detached_task(
                    _finalize_allow_downstream_history(
                        history_entry_id=history_id,
                        workflow_id=workflow.id,
                        workflow_name=workflow.name,
                        owner_id=workflow.owner_id,
                        credentials_owner_id=user_id,
                        workflow_nodes=copy.deepcopy(workflow.nodes),
                        workflow_cache=copy.deepcopy(workflow_cache),
                        execution_result=execution_result,
                    )
                )
            else:
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status=execution_result.status,
                    execution_time_ms=execution_result.execution_time_ms,
                )
                execution_result.analytics_recorded = True
                for sub_exec in execution_result.sub_workflow_executions:
                    sub_history = ExecutionHistory(
                        workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                        inputs=_to_json_compatible(sub_exec.inputs),
                        outputs=_to_json_compatible(sub_exec.outputs),
                        node_results=_to_json_compatible(sub_exec.node_results),
                        status=sub_exec.status,
                        execution_time_ms=sub_exec.execution_time_ms,
                        trigger_source=sub_exec.trigger_source,
                    )
                    db.add(sub_history)
                    sub_exec.history_written = True
                    await upsert_workflow_analytics_snapshot(
                        db,
                        workflow_id=uuid.UUID(str(sub_exec.workflow_id)),
                        owner_id=None,
                        workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                        status=sub_exec.status,
                        execution_time_ms=sub_exec.execution_time_ms,
                    )
                await _persist_global_variables_from_execution(
                    db,
                    user_id,
                    workflow.nodes,
                    workflow_cache,
                    execution_result.node_results,
                    execution_result.sub_workflow_executions,
                )
                await db.flush()
            history_entry_id = str(history_id)

        def _nr_to_dict(r: Any) -> dict:
            if isinstance(r, dict):
                return r
            return {
                "node_id": getattr(r, "node_id", ""),
                "node_label": getattr(r, "node_label", ""),
                "node_type": getattr(r, "node_type", ""),
                "status": getattr(r, "status", ""),
                "output": getattr(r, "output", {}),
                "execution_time_ms": getattr(r, "execution_time_ms", 0),
                "error": getattr(r, "error", None),
            }

        node_results_serializable = [_nr_to_dict(r) for r in execution_result.node_results]
        pending_review = _extract_pending_review_from_execution_data(
            execution_result.outputs,
            node_results_serializable,
        )
        run_report: dict[str, Any] = {
            "status": execution_result.status,
            "outputs": execution_result.outputs,
            "node_results": node_results_serializable,
            "execution_time_ms": execution_result.execution_time_ms,
            "execution_history_id": history_entry_id,
            "pending_review": pending_review,
            "error": getattr(execution_result, "error", None),
        }
        if sample_note is not None:
            run_report["sample_file"] = sample_note
        return json.dumps(run_report, default=str)
    except WorkflowCancelledError:
        return json.dumps({"status": "cancelled", "error": "Execution cancelled"})
    except Exception as e:
        logger.exception("Dashboard chat execute_workflow failed")
        return json.dumps({"status": "error", "error": str(e)})


async def resolve_hitl_review_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    action: str,
    request_id: str | None = None,
    review_url: str | None = None,
    edited_text: str | None = None,
    refusal_reason: str | None = None,
    note: str | None = None,
    choice: str | None = None,
    values: dict[str, Any] | None = None,
    conversation_id: str | None = None,
) -> str:
    """Answer a pending HITL request and resume it in the background."""
    hitl_request: HITLRequest | None = None

    if request_id:
        req_clean = request_id.strip()
        request_uuid: uuid.UUID | None = None
        try:
            request_uuid = uuid.UUID(req_clean)
        except ValueError:
            pass

        if request_uuid is not None:
            result = await db.execute(select(HITLRequest).where(HITLRequest.id == request_uuid))
            hitl_request = result.scalar_one_or_none()
        else:
            hitl_request = await get_hitl_request_by_token(db, req_clean)
    elif review_url:
        token = ""
        try:
            parsed = urlparse(review_url)
            path_parts = [p for p in parsed.path.rstrip("/").split("/") if p]
            token = path_parts[-1] if path_parts else ""
        except Exception:
            token = ""
        if not token:
            return json.dumps({"status": "error", "error": "Invalid review_url"})
        hitl_request = await get_hitl_request_by_token(db, token)
    else:
        return json.dumps(
            {
                "status": "error",
                "error": "request_id or review_url is required to resolve HITL review",
            }
        )

    if hitl_request is None:
        codex_followup: CodexFollowupRequest | None = None
        is_codex_url = False

        if request_id:
            req_clean = request_id.strip()
            request_uuid = None
            try:
                request_uuid = uuid.UUID(req_clean)
            except ValueError:
                pass

            if request_uuid is not None:
                res = await db.execute(
                    select(CodexFollowupRequest).where(CodexFollowupRequest.id == request_uuid)
                )
                codex_followup = res.scalar_one_or_none()
            else:
                res = await db.execute(
                    select(CodexFollowupRequest).where(
                        CodexFollowupRequest.public_token == req_clean
                    )
                )
                codex_followup = res.scalar_one_or_none()
        elif review_url:
            try:
                parsed = urlparse(review_url)
                norm_path = parsed.path.rstrip("/")
                path_parts = [p for p in norm_path.split("/") if p]
                # Canonical production route: /codex/followup/<token>
                if len(path_parts) >= 2 and path_parts[-2] == "followup" and "codex" in path_parts:
                    is_codex_url = True
                elif "/codex/followup/" in norm_path or norm_path.endswith("/codex/followup"):
                    is_codex_url = True

                token = path_parts[-1] if path_parts else ""
                if token and is_codex_url:
                    codex_followup = await get_codex_followup_by_token(db, token)
                    if codex_followup is None:
                        try:
                            token_uuid = uuid.UUID(token)
                            res = await db.execute(
                                select(CodexFollowupRequest).where(
                                    CodexFollowupRequest.id == token_uuid
                                )
                            )
                            codex_followup = res.scalar_one_or_none()
                        except ValueError:
                            pass
            except Exception:
                pass

        if codex_followup is not None or is_codex_url:
            return json.dumps(
                {
                    "status": "error",
                    "error": (
                        "This identifier belongs to a Codex follow-up question, not a human-in-the-loop review. "
                        "Codex follow-ups cannot be resolved as an approval; please answer the question via the provided answer link."
                    ),
                }
            )

        return json.dumps({"status": "error", "error": "Review request not found"})

    try:
        if hitl_request.deciders_only:
            await ensure_may_decide(db, hitl_request, user_id)
        elif await get_workflow_for_user(db, hitl_request.workflow_id, user_id) is None:
            return json.dumps({"status": "error", "error": "Workflow not found or no access"})
        ensure_hitl_request_is_actionable(hitl_request)
        normalized_action = str(action or "").strip().lower()
        if normalized_action not in {"accept", "edit", "refuse", "changes", "answer"}:
            return json.dumps({"status": "error", "error": "Invalid action"})
        decision = decision_from_heym(
            hitl_request,
            normalized_action,
            edited_text=edited_text,
            refusal_reason=refusal_reason,
            note=note,
            choice=choice,
            values=values,
        )
        stored = await store_decision(
            db,
            hitl_request,
            decision,
            by=DecidedBy(user_id),
            place=DecidedIn(IN_CHAT, conversation_id or ""),
        )
        if not stored:
            # Lost the race against a concurrent decision (or the request expired
            # mid-flight); report it instead of overwriting the winner.
            raise await refresh_hitl_request_after_lost_claim(db, hitl_request)
    except HTTPException as exc:
        return json.dumps({"status": "error", "error": str(exc.detail)})

    spawn_background_task(resume_hitl_request_in_background(hitl_request.id))
    if isinstance((hitl_request.original_agent_output or {}).get("_slack"), dict):
        from app.services.slack_interactions import close_slack_message

        spawn_background_task(close_slack_message(hitl_request.id))
    return json.dumps(
        {
            "status": "resolved",
            "request_id": str(hitl_request.id),
            "execution_history_id": str(hitl_request.execution_history_id),
            "workflow_name": hitl_request.workflow_name,
            "agent_label": hitl_request.agent_label,
            "decision": normalized_action,
        }
    )


async def wait_for_execution_update_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    execution_history_id: str,
    interval_seconds: int = 5,
    max_checks: int = 5,
) -> str:
    """Wait and re-check a workflow execution history entry."""
    try:
        history_uuid = uuid.UUID(execution_history_id)
    except ValueError:
        return json.dumps({"status": "error", "error": "Invalid execution_history_id"})

    safe_interval_seconds = min(max(int(interval_seconds or 5), 1), 30)
    safe_max_checks = min(max(int(max_checks or 5), 1), 10)

    checks: list[dict[str, Any]] = []
    latest_history: ExecutionHistory | None = None

    for attempt in range(1, safe_max_checks + 1):
        if attempt > 1:
            await asyncio.sleep(safe_interval_seconds)

        result = await db.execute(
            select(ExecutionHistory).where(ExecutionHistory.id == history_uuid)
        )
        latest_history = result.scalar_one_or_none()
        if latest_history is None:
            return json.dumps({"status": "error", "error": "Execution history not found"})

        workflow = await get_workflow_for_user(db, latest_history.workflow_id, user_id)
        if workflow is None:
            return json.dumps({"status": "error", "error": "Workflow not found or no access"})

        checks.append(
            {
                "attempt": attempt,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "status": latest_history.status,
            }
        )
        if latest_history.status not in {"pending", "running"}:
            break

    if latest_history is None:
        return json.dumps({"status": "error", "error": "Execution history not found"})

    workflow = await get_workflow_for_user(db, latest_history.workflow_id, user_id)
    workflow_name = workflow.name if workflow else ""
    pending_review = _extract_pending_review_from_execution_data(
        latest_history.outputs or {},
        latest_history.node_results or [],
    )
    return json.dumps(
        {
            "status": latest_history.status,
            "execution_history_id": str(latest_history.id),
            "workflow_id": str(latest_history.workflow_id),
            "workflow_name": workflow_name,
            "checks_performed": len(checks),
            "interval_seconds": safe_interval_seconds,
            "checks": checks,
            "outputs": latest_history.outputs or {},
            "node_results": latest_history.node_results or [],
            "pending_review": pending_review,
            "execution_time_ms": latest_history.execution_time_ms,
            "started_at": latest_history.started_at.isoformat()
            if latest_history.started_at
            else None,
        },
        default=str,
    )


def _build_workflow_content_summary(workflow: Workflow) -> dict[str, Any]:
    """Build a short content summary of a workflow for LLM context (nodes, sticky notes, cron, etc.)."""
    nodes_out: list[dict[str, Any]] = []
    node_list = workflow.nodes if isinstance(workflow.nodes, list) else []
    for n in node_list:
        if not isinstance(n, dict):
            continue
        node_type = n.get("type") or "unknown"
        data = n.get("data") if isinstance(n.get("data"), dict) else {}
        label = data.get("label", "")
        entry: dict[str, Any] = {"type": node_type, "label": label}
        if node_type == "sticky":
            entry["note"] = data.get("note") or ""
        elif node_type == "cron":
            entry["cron_expression"] = data.get("cronExpression") or ""
        elif node_type == "wait":
            duration = data.get("duration")
            if duration is not None:
                entry["duration_ms"] = duration
        elif node_type in ("sendEmail", "gmailSend", "outlookSend"):
            to_addr = data.get("to") or ""
            if to_addr:
                entry["to"] = to_addr
        elif node_type == "http":
            curl = data.get("curl") or ""
            if curl:
                entry["curl"] = curl[:500] + ("..." if len(curl) > 500 else "")
        nodes_out.append(entry)
    edges_out: list[dict[str, str]] = []
    edge_list = workflow.edges if isinstance(workflow.edges, list) else []
    for e in edge_list:
        if not isinstance(e, dict):
            continue
        edges_out.append(
            {
                "source": str(e.get("source", "")),
                "target": str(e.get("target", "")),
            }
        )
    return {
        "name": workflow.name,
        "nodes": nodes_out,
        "edges": edges_out,
    }


def _build_workflow_full_dsl(workflow: Workflow) -> dict[str, Any]:
    """Return full workflow DSL (nodes + edges with all data) for detailed queries."""
    nodes = without_record_data(workflow.nodes) if isinstance(workflow.nodes, list) else []
    edges = workflow.edges if isinstance(workflow.edges, list) else []
    return {
        "name": workflow.name,
        "description": workflow.description or "",
        "nodes": nodes,
        "edges": edges,
    }


async def get_workflow_definition_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    workflow_id_str: str,
    full_details: bool = False,
    node_ids: object = None,
) -> str:
    """Return workflow content as JSON string for dashboard chat tool. No execution."""
    try:
        wid = uuid.UUID(workflow_id_str)
    except ValueError:
        return json.dumps({"error": "Invalid workflow_id"})
    workflow = await get_workflow_for_user(db, wid, user_id)
    if workflow is None:
        return json.dumps({"error": "Workflow not found or no access"})
    wanted = [str(ref) for ref in node_ids if ref] if isinstance(node_ids, list) else []
    if wanted or full_details:
        content = read_workflow(_build_workflow_full_dsl(workflow), wanted, MAX_TOOL_RESULT_CHARS)
    else:
        content = _build_workflow_content_summary(workflow)
    return json.dumps(content, default=str)


def _unwrap_stored_value(stored: dict) -> object:
    """Unwrap value from stored dict."""
    if isinstance(stored, dict) and "v" in stored:
        return stored["v"]
    return stored


async def get_global_variables_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    name: str | None = None,
) -> str:
    """Return global variables for dashboard chat tool. List all or get one by name."""
    result = await db.execute(
        select(GlobalVariable)
        .where(GlobalVariable.owner_id == user_id)
        .order_by(GlobalVariable.name.asc())
    )
    variables = result.scalars().all()
    if name:
        for v in variables:
            if v.name == name:
                return json.dumps(
                    {"value": _unwrap_stored_value(v.value), "value_type": v.value_type},
                    default=str,
                )
        return json.dumps({"error": f"Variable '{name}' not found"})
    out = [
        {
            "name": v.name,
            "value": _unwrap_stored_value(v.value),
            "value_type": v.value_type,
        }
        for v in variables
    ]
    return json.dumps({"variables": out}, default=str)


async def get_teams_tool(
    db: AsyncSession,
    user_id: uuid.UUID,
    team_name: str | None = None,
) -> str:
    """Return teams the user is a member of for dashboard chat tool."""
    stmt = (
        select(Team)
        .join(TeamMember, TeamMember.team_id == Team.id)
        .where(TeamMember.user_id == user_id)
        .order_by(Team.created_at.desc())
    )
    if team_name and team_name.strip():
        term = f"%{team_name.strip().lower()}%"
        stmt = stmt.where(Team.name.ilike(term))
    result = await db.execute(stmt)
    teams = result.scalars().unique().all()

    out: list[dict[str, Any]] = []
    for team in teams:
        members_result = await db.execute(
            select(TeamMember, User)
            .join(User, User.id == TeamMember.user_id)
            .where(TeamMember.team_id == team.id)
        )
        members = [{"email": u.email, "name": u.name or ""} for _tm, u in members_result.all()]
        out.append(
            {
                "id": str(team.id),
                "name": team.name,
                "description": team.description or "",
                "member_count": len(members),
                "members": members,
            }
        )
    return json.dumps({"teams": out, "count": len(out)}, default=str)


MAX_DASHBOARD_CHAT_TOOL_ROUNDS = 66

IMAGE_PLACEHOLDER = "[image omitted - see workflow execution in UI]"


def _is_base64_image(s: str) -> bool:
    """Check if string looks like base64 image data."""
    if not isinstance(s, str) or len(s) < 100:
        return False
    return s.startswith("data:image/") or (
        s.startswith("/9j/") or s.startswith("iVBOR")  # JPEG/PNG base64
    )


def _extract_images_from_outputs(obj: Any) -> list[str]:
    """Recursively extract base64 image strings from workflow outputs and return as data URLs (deduplicated)."""
    out: list[str] = []
    seen: set[str] = set()

    def _collect(o: Any) -> None:
        if isinstance(o, str):
            if _is_base64_image(o):
                url = o if o.startswith("data:image/") else f"data:image/png;base64,{o}"
                if url not in seen:
                    seen.add(url)
                    out.append(url)
        elif isinstance(o, dict):
            for v in o.values():
                _collect(v)
        elif isinstance(o, list):
            for v in o:
                _collect(v)

    _collect(obj)
    return out


def _sanitize_for_llm_context(obj: Any) -> Any:
    """Recursively replace base64 image strings with placeholder to avoid context overflow."""
    if isinstance(obj, str):
        return IMAGE_PLACEHOLDER if _is_base64_image(obj) else obj
    if isinstance(obj, dict):
        return {k: _sanitize_for_llm_context(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_for_llm_context(v) for v in obj]
    return obj


def _extract_pending_review_from_candidate(candidate: Any) -> dict[str, Any] | None:
    if not isinstance(candidate, dict):
        return None

    # Check if candidate represents a Codex pause
    is_codex = (
        candidate.get("kind") == "codex"
        or candidate.get("type") == "codex"
        or candidate.get("status") == "needs_input"
        or bool(candidate.get("answerUrl") or candidate.get("answer_url"))
    )

    if is_codex:
        answer_url = str(candidate.get("answerUrl") or candidate.get("answer_url") or "").strip()
        if not answer_url:
            return None
        payload: dict[str, str] = {
            "kind": "codex",
            "summary": str(candidate.get("summary") or "").strip(),
            "question": str(candidate.get("question") or "").strip(),
            "answer_url": answer_url,
        }
        request_id = str(candidate.get("requestId") or candidate.get("request_id") or "").strip()
        expires_at = str(candidate.get("expiresAt") or candidate.get("expires_at") or "").strip()
        if request_id:
            payload["request_id"] = request_id
        if expires_at:
            payload["expires_at"] = expires_at
        return payload

    review_url = str(candidate.get("reviewUrl") or candidate.get("review_url") or "").strip()
    if not review_url:
        return None

    payload: dict[str, Any] = {
        "kind": "hitl",
        "summary": str(candidate.get("summary") or "").strip(),
        "draft_text": str(candidate.get("draftText") or candidate.get("draft_text") or "").strip(),
        "review_url": review_url,
    }
    request_id = str(candidate.get("requestId") or candidate.get("request_id") or "").strip()
    expires_at = str(candidate.get("expiresAt") or candidate.get("expires_at") or "").strip()

    if request_id:
        payload["request_id"] = request_id
    if expires_at:
        payload["expires_at"] = expires_at
    if isinstance(candidate.get("ask"), dict):
        payload["ask"] = candidate["ask"]

    return payload


def _extract_pending_review_from_execution_data(
    outputs: Any, node_results: Any
) -> dict[str, Any] | None:
    if isinstance(outputs, dict):
        for value in outputs.values():
            payload = _extract_pending_review_from_candidate(value)
            if payload:
                return payload

    if isinstance(node_results, list):
        for node_result in node_results:
            if not isinstance(node_result, dict):
                continue
            payload = _extract_pending_review_from_candidate(node_result.get("output"))
            if payload:
                return payload

    return None


# About 24k tokens, which leaves room for the system prompt and the history.
MAX_TOOL_RESULT_CHARS = 96_000


def _sanitize_tool_result_for_llm(result_json: str, tool_name: str) -> str:
    """Sanitize tool result before sending to LLM: strip base64 images, cap size."""
    try:
        data = json.loads(result_json)
    except (json.JSONDecodeError, TypeError):
        return result_json[:8000] + ("..." if len(result_json) > 8000 else "")

    if (
        tool_name in {"execute_workflow", "wait_for_execution_update"}
        and isinstance(data, dict)
        and data.get("status") == "pending"
    ):
        pending_review = data.get("pending_review")
        if isinstance(pending_review, dict):
            compact_pending = {
                "status": "pending",
                "execution_history_id": data.get("execution_history_id"),
                "workflow_id": data.get("workflow_id"),
                "workflow_name": data.get("workflow_name"),
                "pending_review": pending_review,
            }
            return json.dumps(_sanitize_for_llm_context(compact_pending), default=str)

    sanitized = _sanitize_for_llm_context(data)
    out = json.dumps(sanitized, default=str)

    if len(out) > MAX_TOOL_RESULT_CHARS:
        summary = _summarize_tool_result(tool_name, result_json)
        out = json.dumps({"truncated": True, "summary": summary, "original_length": len(out)})
    return out


def _extract_pending_hitl_review_payload(result_json: str) -> dict[str, Any] | None:
    try:
        data = json.loads(result_json)
    except (json.JSONDecodeError, TypeError):
        return None

    if not isinstance(data, dict) or data.get("status") != "pending":
        execution = data.get("execution") if isinstance(data, dict) else None
        if not isinstance(execution, dict) or execution.get("status") != "pending":
            return None
        data = execution

    top_level_pending = data.get("pending_review")
    if isinstance(top_level_pending, dict):
        if (
            top_level_pending.get("kind") == "codex"
            or top_level_pending.get("type") == "codex"
            or bool(top_level_pending.get("answer_url") or top_level_pending.get("answerUrl"))
        ):
            return None

        review_url = str(
            top_level_pending.get("review_url") or top_level_pending.get("reviewUrl") or ""
        ).strip()
        if review_url:
            return {
                "kind": "hitl",
                "summary": str(top_level_pending.get("summary") or "").strip(),
                "draft_text": str(
                    top_level_pending.get("draft_text") or top_level_pending.get("draftText") or ""
                ).strip(),
                "review_url": review_url,
                **(
                    {"ask": top_level_pending["ask"]}
                    if isinstance(top_level_pending.get("ask"), dict)
                    else {}
                ),
            }

    outputs = data.get("outputs") or {}
    if isinstance(outputs, dict):
        for value in outputs.values():
            payload = _extract_pending_review_from_candidate(value)
            if payload:
                if payload.get("kind") == "codex" or payload.get("type") == "codex":
                    return None
                return payload

    node_results = data.get("node_results") or []
    if isinstance(node_results, list):
        for node_result in node_results:
            if not isinstance(node_result, dict):
                continue
            payload = _extract_pending_review_from_candidate(node_result.get("output"))
            if payload:
                if payload.get("kind") == "codex" or payload.get("type") == "codex":
                    return None
                return payload

    return None


def _summarize_tool_result(tool_name: str, result_json: str) -> str:
    """Turn tool result JSON into a short summary for run history steps."""
    try:
        data = json.loads(result_json)
    except (json.JSONDecodeError, TypeError):
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == "list_workflows":
        count = data.get("count", 0) if isinstance(data, dict) else 0
        return f"{count} workflow(s) listed"
    if tool_name == "execute_workflow":
        if not isinstance(data, dict):
            return str(data)[:200]
        status = data.get("status", "")
        err = data.get("error")
        if err:
            return f"Error: {str(err)[:150]}"
        if status == "success":
            outputs = data.get("outputs") or {}
            if isinstance(outputs, dict) and outputs:
                parts = [f"Status: {status}"]
                for k, v in list(outputs.items())[:2]:
                    vstr = str(v)[:80] + ("..." if len(str(v)) > 80 else "")
                    parts.append(f"{k}: {vstr}")
                return " · ".join(parts)
            return "Workflow completed successfully"
        return f"Status: {status}"
    if tool_name == "create_workflow":
        if not isinstance(data, dict):
            return str(data)[:200]
        if data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        if data.get("status") == "requires_credentials":
            types = sorted(
                {
                    credential_type
                    for need in data.get("needs") or []
                    for credential_type in need.get("credential_types") or []
                }
            )
            return f"Needs credentials: {', '.join(types)}"[:200]
        if data.get("status") == "requires_data_table":
            return "Data table choice required"
        workflow_name = str(data.get("workflow_name") or "").strip()
        if workflow_name:
            return f"Created workflow: {workflow_name}"
        return f"Status: {str(data.get('status') or '')[:80]}"
    if tool_name == "edit_workflow":
        if not isinstance(data, dict):
            return str(data)[:200]
        if data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        if data.get("status") == "requires_credentials":
            types = sorted(
                {
                    credential_type
                    for need in data.get("needs") or []
                    for credential_type in need.get("credential_types") or []
                }
            )
            return f"Needs credentials: {', '.join(types)}"[:200]
        if data.get("status") == "requires_data_table":
            return "Data table choice required"
        workflow_name = str(data.get("workflow_name") or "").strip()
        if workflow_name:
            return f"Updated workflow: {workflow_name}"
        return f"Status: {str(data.get('status') or '')[:80]}"
    if tool_name == "resolve_hitl_review":
        if not isinstance(data, dict):
            return str(data)[:200]
        if data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        decision = str(data.get("decision") or "").strip()
        workflow_name = str(data.get("workflow_name") or "").strip()
        if workflow_name and decision:
            return f"HITL review resolved: {workflow_name} ({decision})"
        return f"Status: {str(data.get('status') or '')[:80]}"
    if tool_name == "wait_for_execution_update":
        if not isinstance(data, dict):
            return str(data)[:200]
        if data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        status = str(data.get("status") or "").strip()
        checks_performed = int(data.get("checks_performed") or 0)
        workflow_name = str(data.get("workflow_name") or "").strip()
        if workflow_name and status:
            return f"Execution status after {checks_performed} check(s): {workflow_name} ({status})"
        return f"Status: {status}"
    if tool_name == "get_workflow_definition":
        if not isinstance(data, dict):
            return str(data)[:200]
        if data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        name = data.get("name", "")
        nodes = data.get("nodes") or []
        n = len(nodes) if isinstance(nodes, list) else 0
        if data.get("too_large"):
            return f"Workflow outline retrieved: {name!r} ({n} node(s))"
        return f"Workflow content retrieved: {name!r} ({n} node(s))"
    if tool_name == "get_analytics_stats":
        if not isinstance(data, dict):
            return str(data)[:200]
        total = data.get("total_executions", 0) or 0
        rate = data.get("success_rate", 0) or 0
        return f"Analytics: {total} executions, {rate:.0f}% success"
    if tool_name == "get_analytics_breakdown":
        if not isinstance(data, dict):
            return str(data)[:200]
        ran = data.get("workflows_run", 0) or 0
        failed = len(data.get("most_failed_workflows") or [])
        summary = f"Breakdown: {ran} workflow(s) ran, {failed} with errors"
        by_time = data.get("node_types_by_time") or []
        if by_time and isinstance(by_time[0], dict) and by_time[0].get("node_type"):
            summary += f", most time in {by_time[0]['node_type']} nodes"
        return summary
    if tool_name == LLM_USAGE_TOOL_NAME:
        return summarize_llm_usage(data if isinstance(data, dict) else {})
    if tool_name == "get_recent_executions":
        if isinstance(data, list):
            return f"{len(data)} recent execution(s) listed"
        if isinstance(data, dict) and "executions" in data:
            return f"{len(data.get('executions', []))} recent execution(s) listed"
        return result_json[:150] + ("..." if len(result_json) > 150 else "")
    if tool_name == "get_workflow_run_history":
        if isinstance(data, dict) and data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        if isinstance(data, dict) and "execution_id" in data and "nodes" in data:
            return f"Run detail: {data.get('status')} ({data.get('node_count', 0)} node(s))"
        if isinstance(data, dict) and "total_runs" in data:
            return (
                f"{int(data.get('total_runs') or 0)} run(s), "
                f"{int(data.get('returned') or 0)} listed"
            )
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == EDIT_HISTORY_TOOL_NAME:
        return summarize_edit_history(data if isinstance(data, dict) else {})
    if tool_name == "get_active_executions":
        if isinstance(data, dict) and data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        if isinstance(data, dict) and "count" in data:
            count = int(data.get("count") or 0)
            if count == 0:
                return "No workflows are running right now"
            pending = int(data.get("pending_count") or 0)
            queued = int(data.get("queued_count") or 0)
            suffix = f", {pending} awaiting review" if pending else ""
            suffix += f", {queued} queued" if queued else ""
            return f"{count} active execution(s){suffix}"
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == "search_documentation":
        if isinstance(data, dict) and "results" in data:
            results = data.get("results", [])
            return f"{len(results)} doc(s) found"
        if isinstance(data, dict) and "error" in data:
            return f"Error: {str(data.get('error'))[:150]}"
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == "get_teams":
        if isinstance(data, dict) and "teams" in data:
            count = len(data.get("teams", []))
            return f"{count} team(s) listed"
        if isinstance(data, dict) and "error" in data:
            return f"Error: {str(data.get('error'))[:150]}"
        return result_json[:150] + ("..." if len(result_json) > 150 else "")
    if tool_name == "get_global_variables":
        if isinstance(data, dict) and "error" in data:
            return f"Error: {str(data.get('error'))[:150]}"
        if isinstance(data, dict) and "variables" in data:
            vars_list = data.get("variables", [])
            return f"{len(vars_list)} variable(s)"
        if isinstance(data, dict) and "value" in data:
            return "Variable value retrieved"
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == "get_schedule_events":
        if isinstance(data, dict) and "error" in data:
            return f"Error: {str(data.get('error'))[:150]}"
        if isinstance(data, dict) and "total" in data:
            return f"{int(data.get('total') or 0)} scheduled occurrence(s)"
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name == "list_data_tables":
        if isinstance(data, dict) and "count" in data:
            return f"{int(data.get('count') or 0)} data table(s) listed"
        return result_json[:150] + ("..." if len(result_json) > 150 else "")
    if tool_name == "create_data_table":
        if isinstance(data, dict) and data.get("error"):
            return f"Error: {str(data.get('error'))[:150]}"
        if isinstance(data, dict) and data.get("created"):
            table = data.get("table") or {}
            column_count = len(table.get("columns") or [])
            return f"Created data table {table.get('name')!r} with {column_count} column(s)"
        return result_json[:200] + ("..." if len(result_json) > 200 else "")
    if tool_name in DASHBOARD_TOOL_NAMES:
        return summarize_dashboard_tool(tool_name, data)
    if tool_name in DASHBOARD_BUILD_TOOL_NAMES:
        return summarize_dashboard_build_tool(tool_name, data)
    if tool_name in DATA_TABLE_TOOL_NAMES:
        return summarize_data_table_tool(tool_name, data)
    if tool_name in FOLDER_TOOL_NAMES:
        return summarize_folder_tool(tool_name, data)
    if tool_name in KNOWLEDGE_BASE_TOOL_NAMES:
        return summarize_knowledge_base_tool(tool_name, data if isinstance(data, dict) else {})
    if tool_name in USER_MEMORY_TOOL_NAMES:
        return summarize_user_memory_tool(tool_name, data)
    if tool_name in BOARD_TOOL_NAMES:
        return summarize_board_tool(tool_name, data if isinstance(data, dict) else {})
    return result_json[:200] + ("..." if len(result_json) > 200 else "")


def _chat_tool_lifecycle_status(
    tool_name: str,
    tool_result: Any,
    explicit_status: str | None = None,
) -> str:
    """Derive dashboard-chat tool status from structured execution data."""
    from app.services.agent_tool_observability import normalize_tool_call_status

    def _normalized_lifecycle(status: Any) -> str | None:
        if not isinstance(status, str) or not status.strip():
            return None
        normalized = normalize_tool_call_status(status)
        return None if normalized == "unknown" else normalized

    if explicit_status:
        normalized = _normalized_lifecycle(explicit_status)
        if normalized is not None:
            return normalized

    structured_result = tool_result
    if isinstance(tool_result, str):
        try:
            structured_result = json.loads(tool_result)
        except (json.JSONDecodeError, TypeError):
            return "success"
    if not isinstance(structured_result, dict):
        return "success"

    error = structured_result.get("error")
    if error is not None:
        normalized = _normalized_lifecycle(structured_result.get("status"))
        if normalized is not None:
            return normalized
        return "error"

    # Card and run status is domain data (for example active/error), not tool lifecycle state.
    if tool_name not in {"get_card_detail", "get_workflow_run_history"}:
        normalized = _normalized_lifecycle(structured_result.get("status"))
        if normalized is not None:
            return normalized

    execution = structured_result.get("execution")
    if isinstance(execution, dict):
        nested_error = execution.get("error")
        nested_status = execution.get("status")
        if nested_error is not None:
            normalized = _normalized_lifecycle(nested_status)
            if normalized is not None:
                return normalized
            return "error"
        normalized = _normalized_lifecycle(nested_status)
        if normalized is not None:
            return normalized
    return "success"


def _tool_end_yield(
    tc_id: str,
    summary: str,
    ms: float,
    *,
    status: str,
) -> str:
    return (
        "data: "
        + json.dumps(
            {
                "type": "tool_end",
                "id": tc_id,
                "response_summary": summary,
                "elapsed_ms": ms,
                "status": status,
            }
        )
        + "\n\n"
    )


def _can_build_dashboards(build: "ChatBuildSession | None") -> bool:
    """Whether a turn may create dashboards and build widget graphs: a build turn that is not an
    AI edit of one workflow or a skill-only turn."""
    return (
        build is not None
        and not build.request.skill_only
        and build.request.target_workflow_id is None
    )


def _turn_session_id(
    trace_context: LLMTraceContext | None, build: "ChatBuildSession | None"
) -> str | None:
    """The conversation's OpenCode session, which the turn's own widget model calls share."""
    if trace_context is not None and trace_context.session_id:
        return trace_context.session_id
    return build.llm_session_id if build is not None else None


def _cancelled_tool_end_yield(
    tc_id: str,
    *,
    name: str,
    step_label: str,
    request: dict[str, Any],
    result: str | None,
    step_start: float,
    run_steps: list[dict[str, Any]],
) -> str:
    """Close an already-started Chat tool with a terminal cancelled lifecycle event."""
    step_ms = round((time.time() - step_start) * 1000, 2)
    summary = _summarize_tool_result(name, result) if result is not None else "Execution cancelled"
    run_steps.append(
        {
            "label": step_label,
            "tool": name,
            "request": request,
            "response_summary": summary,
            "execution_time_ms": step_ms,
        }
    )
    return _tool_end_yield(tc_id, summary, step_ms, status="cancelled")


def _round_event(event: RoundDraft | RoundProgress, round_number: int) -> str:
    """A streamed round's draft text or tool-writing line as a chat stream event."""
    if isinstance(event, RoundDraft):
        payload: dict[str, Any] = {"type": "draft", "round": round_number, "text": event.text}
    else:
        payload = {"type": "progress", "round": round_number, "message": event.message}
    return "data: " + json.dumps(payload) + "\n\n"


def _context_breakdown(
    base_system_prompt: str,
    workflows_block: str,
    user_rules: str,
    history: list[dict],
    attachment_content: str | None,
) -> dict[str, int]:
    from app.services.context_compressor import _estimate_tokens

    def _tok(text: str) -> int:
        if not text:
            return 0
        return _estimate_tokens([{"role": "system", "content": text}])

    return {
        "system": _tok(base_system_prompt),
        "workflows": _tok(workflows_block),
        "user_rules": _tok(user_rules),
        "history": _estimate_tokens(history),
        "attachment": _tok(attachment_content or ""),
    }


async def stream_dashboard_chat(
    client: OpenAI,
    model: str,
    system_prompt: str,
    messages: list[dict],
    db: AsyncSession,
    user: User,
    provider: str,
    public_base_url: str,
    trace_context: LLMTraceContext | None = None,
    cancel_event: Event | None = None,
    attachments: Sequence[FileAttachment] = (),
    selected_credential: Credential | None = None,
    *,
    system_prompt_parts: Any | None = None,
    credential_mode: CredentialPromptMode = CredentialPromptMode.ASK_AND_CREATE,
    build: "ChatBuildSession | None" = None,
    files: ChatFileTools | None = None,
    work: "ChatWorkTools | None" = None,
    browser: "ChatBrowserTools | None" = None,
    repeat_guard: EarlierReply | None = None,
    team_id: uuid.UUID | None = None,
    journal: TurnJournal | None = None,
) -> AsyncGenerator[str, None]:
    """Run dashboard chat with tool use: loop non-streaming calls with tools until no tool_calls, then yield final content.

    With `build`, the turn may save, test-run and finish workflows (chat build mode).
    With `files`, it may open Drive files in the file sandbox.
    With `work`, it may ask the linked Heym Work.
    With `browser`, it may do tasks on websites in a browser the user watches.
    With `repeat_guard`, a regenerated reply whose earlier version took actions is offered
    read-only tools only, and any other call it makes is refused without running.
    With `team_id`, the conversation is that team's, and a workflow the turn creates starts
    shared with it.
    With `journal`, every tool call is written down before it runs and its result after, and a
    turn that a restart cut off goes on from what the journal already holds.
    """
    user_id = user.id
    is_reasoning = is_reasoning_model(model)
    base_kwargs: dict[str, Any] = {
        "model": model,
        "tools": DASHBOARD_CHAT_TOOLS,
        "stream": False,
    }
    if not is_reasoning:
        base_kwargs["temperature"] = DASHBOARD_CHAT_TEMPERATURE

    messages_to_use = _append_date_to_user_messages(messages)
    rounds = 0
    if journal is not None:
        messages_to_use = [*messages_to_use, *journal.progress.messages]
        rounds = journal.progress.rounds
    start_time = time.time()
    response_parts: list[str] = []
    run_steps: list[dict[str, Any]] = []
    last_user_message = messages[-1].get("content", "") if messages else ""

    # The whole turn is one trace, shaped like an agent run, so Traces can lay every
    # model call and tool out in order. Offsets start at the routing decision, which
    # ran just before this stream.
    routing = trace_context.model_routing if trace_context else None
    trace_offset_ms = float((routing or {}).get("decisionTotalMs") or 0.0)
    trace_turns: list[dict[str, Any]] = []
    trace_tools: list[dict[str, Any]] = []
    llm_call_started: float | None = None
    turn_trace_recorded = False
    turn_run_recorded = False
    active_tool: dict[str, Any] | None = None

    from app.services.context_compressor import (
        _estimate_tokens,
        get_context_limit,
        hard_compression_target_tokens,
    )

    _context_limit = await asyncio.to_thread(get_context_limit, model, client, user_id)
    _hard_compression_target = hard_compression_target_tokens(_context_limit)
    # Compression summarises over Chat Completions, which these models refuse.
    _compression_unavailable = gateway_protocol(client, model) is not None

    def _emit_context(used_tokens: int) -> str:
        if system_prompt_parts is None:
            breakdown = {
                "system": _estimate_tokens([{"role": "system", "content": system_prompt}]),
                "workflows": 0,
                "user_rules": 0,
                "history": _estimate_tokens(messages_to_use),
                "attachment": 0,
            }
        else:
            breakdown = _context_breakdown(
                base_system_prompt=system_prompt_parts.base_system_prompt
                + getattr(system_prompt_parts, "build_reference", "")
                + getattr(system_prompt_parts, "credentials_block", "")
                + getattr(system_prompt_parts, "build_block", "")
                + getattr(system_prompt_parts, "knowledge_bases_block", ""),
                workflows_block=system_prompt_parts.workflows_block,
                user_rules=system_prompt_parts.user_rules,
                history=messages_to_use,
                attachment_content="".join(item.content for item in attachments) or None,
            )
        return (
            "data: "
            + json.dumps(
                {
                    "type": "context",
                    "used": int(used_tokens),
                    "limit": int(_context_limit),
                    "breakdown": breakdown,
                }
            )
            + "\n\n"
        )

    def _emit_compressed(comp_info: dict[str, Any]) -> str:
        return (
            "data: "
            + json.dumps(
                {
                    "type": "compressed",
                    "messages_compressed": comp_info["messages_compressed"],
                    "tokens_before": comp_info["tokens_before"],
                    "tokens_after": comp_info["tokens_after"],
                    "elapsed_ms": comp_info["elapsed_ms"],
                }
            )
            + "\n\n"
        )

    def _offset_ms(moment: float) -> float:
        return round(trace_offset_ms + (moment - start_time) * 1000, 2)

    def _call_kwargs() -> dict[str, Any]:
        # Build mode's tools change during the turn: the test budget can run out.
        tools = build.tools(DASHBOARD_CHAT_TOOLS) if build is not None else DASHBOARD_CHAT_TOOLS
        if files is not None:
            tools = [*tools, *files.schemas()]
        if work is not None:
            tools = [*tools, *work.schemas()]
        if browser is not None:
            tools = [*tools, *browser.schemas()]
        if repeat_guard is not None:
            tools = repeat_guard.filter_tools(tools)
        return {
            **base_kwargs,
            "tools": tools,
            "messages": [{"role": "system", "content": system_prompt}] + messages_to_use,
        }

    def _record_llm_turn(
        started: float,
        duration_ms: float,
        *,
        usage: Any = None,
        tool_calls: int | None = 0,
        text: str | None = None,
        error: str | None = None,
        cancelled: bool = False,
    ) -> None:
        entry: dict[str, Any] = {
            "turn": len(trace_turns) + 1,
            "startMs": _offset_ms(started),
            "durationMs": round(duration_ms, 2),
            "model": model,
            "provider": provider,
            "toolCalls": tool_calls,
        }
        for key, attr in (
            ("promptTokens", "prompt_tokens"),
            ("completionTokens", "completion_tokens"),
            ("totalTokens", "total_tokens"),
        ):
            value = getattr(usage, attr, None)
            if isinstance(value, int):
                entry[key] = value
        if text:
            entry["textChars"] = len(text)
        if error:
            entry["error"] = error
        if cancelled:
            entry["cancelled"] = True
        trace_turns.append(entry)

    def _turn_token_total(key: str) -> int | None:
        values = [turn[key] for turn in trace_turns if isinstance(turn.get(key), int)]
        return sum(values) if values else None

    def _record_turn_trace(error: str | None = None, *, cancelled: bool = False) -> None:
        nonlocal turn_trace_recorded, llm_call_started
        if turn_trace_recorded or trace_context is None:
            return
        if llm_call_started is not None:
            _record_llm_turn(
                llm_call_started,
                (time.time() - llm_call_started) * 1000,
                tool_calls=None,
                error=error,
                cancelled=cancelled,
            )
        llm_call_started = None
        if not trace_turns and error is None and not cancelled:
            return
        turn_trace_recorded = True
        elapsed_ms = round((time.time() - start_time) * 1000, 2)
        prompt_tokens = _turn_token_total("promptTokens")
        completion_tokens = _turn_token_total("completionTokens")
        total_tokens = _turn_token_total("totalTokens")
        response: dict[str, Any] = {
            "text": "".join(response_parts),
            "model": model,
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
            },
            "elapsed_ms": elapsed_ms,
            "turn_timings": trace_turns,
        }
        tools = list(trace_tools)
        if cancelled and active_tool is not None:
            tools.append(
                {
                    **active_tool,
                    "status": "cancelled",
                    "elapsed_ms": round(elapsed_ms + trace_offset_ms - active_tool["start_ms"], 2),
                    "result_chars": 0,
                }
            )
        if tools:
            response["tool_calls"] = tools
            response["tool_metrics"] = summarize_tool_calls(tools)
        if cancelled:
            response["cancelled"] = True
        record_llm_trace(
            context=trace_context,
            request_type="chat.completions",
            request={
                **base_kwargs,
                "messages": [{"role": "system", "content": system_prompt}] + messages_to_use,
            },
            response=response,
            model=model,
            provider=provider,
            error=error,
            elapsed_ms=elapsed_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )

    def _record_dashboard_run(
        status: str, elapsed_ms: float, trace_error: str | None = None
    ) -> None:
        nonlocal turn_run_recorded
        if turn_run_recorded:
            return
        turn_run_recorded = True
        _record_turn_trace(trace_error, cancelled=status == "cancelled")
        record_run_history(
            user_id=user_id,
            run_type="dashboard_chat",
            workflow_id=None,
            inputs={"message": last_user_message},
            outputs={"text": "".join(response_parts)},
            status=status,
            execution_time_ms=elapsed_ms,
            trigger_source="dashboard_chat",
            steps=run_steps,
        )

    finished_summary: str | None = None
    truncated_rounds = 0
    try:
        while rounds < MAX_DASHBOARD_CHAT_TOOL_ROUNDS:
            if cancel_event is not None and cancel_event.is_set():
                elapsed_ms = (time.time() - start_time) * 1000
                _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                return
            rounds += 1
            from app.services.context_compressor import (
                hard_compress_messages,
                maybe_compress_messages,
            )

            if _compression_unavailable:
                hard_compress_messages = maybe_compress_messages = skip_compression

            messages_for_call = [{"role": "system", "content": system_prompt}] + messages_to_use
            compressed, comp_info = await maybe_compress_messages(
                messages_for_call,
                model=model,
                client=client,
                context_limit_tokens=_context_limit,
            )
            if comp_info is not None:
                messages_to_use = [m for m in compressed if m.get("role") != "system"]
                yield _emit_compressed(comp_info)

            messages_for_call = [{"role": "system", "content": system_prompt}] + messages_to_use
            if _estimate_tokens(messages_for_call) >= _context_limit:
                compressed, comp_info = await hard_compress_messages(
                    messages_for_call,
                    model=model,
                    client=client,
                    target_tokens=_hard_compression_target,
                )
                if comp_info is not None:
                    messages_to_use = [m for m in compressed if m.get("role") != "system"]
                    yield _emit_compressed(comp_info)

            kwargs = _call_kwargs()
            round_start = time.time()
            llm_call_started = round_start
            try:
                response = None
                async for event in stream_round(client, cancel_event, **kwargs):
                    if isinstance(event, RoundAnswer):
                        response = event.completion
                    else:
                        yield _round_event(event, rounds)
                if response is None:
                    elapsed_ms = (time.time() - start_time) * 1000
                    _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                    return
            except Exception as exc:
                if not _is_context_overflow_error(exc):
                    raise
                retry_target = max(
                    2_000,
                    min(_hard_compression_target, int(_context_limit * 0.5)),
                )
                compressed, comp_info = await hard_compress_messages(
                    [{"role": "system", "content": system_prompt}] + messages_to_use,
                    model=model,
                    client=client,
                    target_tokens=retry_target,
                )
                if comp_info is None:
                    raise
                messages_to_use = [m for m in compressed if m.get("role") != "system"]
                yield _emit_compressed(comp_info)
                kwargs = _call_kwargs()
                round_start = time.time()
                llm_call_started = round_start
                response = None
                async for event in stream_round(client, cancel_event, **kwargs):
                    if isinstance(event, RoundAnswer):
                        response = event.completion
                    else:
                        yield _round_event(event, rounds)
                if response is None:
                    elapsed_ms = (time.time() - start_time) * 1000
                    _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                    return
            round_elapsed_ms = (time.time() - round_start) * 1000
            llm_call_started = None
            usage = getattr(response, "usage", None)
            used_tokens = (
                usage.prompt_tokens
                if usage and getattr(usage, "prompt_tokens", None) is not None
                else _estimate_tokens(
                    [{"role": "system", "content": system_prompt}] + messages_to_use
                )
            )
            yield _emit_context(used_tokens)
            choice = response.choices[0] if response.choices else None
            if not choice:
                elapsed_ms = (time.time() - start_time) * 1000
                _record_llm_turn(round_start, round_elapsed_ms, usage=usage, error="No response")
                _record_dashboard_run("error", round(elapsed_ms, 2), trace_error="No response")
                yield f"data: {json.dumps({'type': 'error', 'message': 'No response'})}\n\n"
                return

            msg = choice.message
            _record_llm_turn(
                round_start,
                round_elapsed_ms,
                usage=usage,
                tool_calls=len(msg.tool_calls) if msg.tool_calls else 0,
                text=msg.content,
            )
            if not msg.tool_calls:
                if cancel_event is not None and cancel_event.is_set():
                    elapsed_ms = (time.time() - start_time) * 1000
                    _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                    return
                if msg.content:
                    response_parts.append(msg.content)
                    yield f"data: {json.dumps({'type': 'content', 'text': msg.content})}\n\n"
                if build is not None:
                    question = await build.closing_question("".join(response_parts))
                    if question:
                        response_parts.append(question)
                        yield f"data: {json.dumps({'type': 'content', 'text': question})}\n\n"
                final_text = "".join(response_parts)
                total_elapsed_ms = (time.time() - start_time) * 1000
                tool_steps_ms = sum(s.get("execution_time_ms", 0) for s in run_steps)
                assistant_step_ms = max(0, round(total_elapsed_ms - tool_steps_ms, 2))
                run_steps.append(
                    {
                        "label": "Assistant response",
                        "tool": None,
                        "request": {},
                        "response_summary": final_text,
                        "execution_time_ms": assistant_step_ms,
                    }
                )
                elapsed_ms = total_elapsed_ms
                _record_dashboard_run("success", round(elapsed_ms, 2))
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

            # Every call of a round cut at the output token limit is refused, complete or not.
            round_truncated = is_truncated_turn(getattr(choice, "finish_reason", None))
            asked = {
                "role": "assistant",
                "content": msg.content or "",
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                    for tc in msg.tool_calls
                ],
            }
            messages_to_use.append(asked)
            if journal is not None:
                await journal.add(asked)
            for tc in msg.tool_calls:
                name = tc.function.name
                tool_started = time.time()
                steps_before_tool = len(run_steps)
                if cancel_event is not None and cancel_event.is_set():
                    elapsed_ms = (time.time() - start_time) * 1000
                    _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                    return
                args, args_error = parse_tool_arguments(tc.function.arguments)
                if round_truncated:
                    args_error = TRUNCATED_TOOL_CALL_ERROR
                active_tool = {
                    "tool_call_id": tc.id,
                    "name": name,
                    "arguments": args,
                    "start_ms": _offset_ms(tool_started),
                }
                tool_group = (
                    build
                    if build is not None and build.handles(name)
                    else files
                    if files is not None and files.handles(name)
                    else work
                    if work is not None and work.handles(name)
                    else browser
                    if browser is not None and browser.handles(name)
                    else None
                )
                if args_error is not None:
                    step_label = f"Not running {name}"
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": {},
                            }
                        )
                        + "\n\n"
                    )
                    result = json.dumps({"error": args_error, "status": "error"})
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": 0.0,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status="error",
                    )
                elif repeat_guard is not None and not repeat_guard.allows(name):
                    step_label = f"Not run again: {name}"
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": {},
                            }
                        )
                        + "\n\n"
                    )
                    result = repeat_guard.refusal(name)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {},
                            "response_summary": NOT_RUN_AGAIN,
                            "execution_time_ms": 0.0,
                        }
                    )
                    yield _tool_end_yield(tc.id, NOT_RUN_AGAIN, 0.0, status="cancelled")
                elif tool_group is not None:
                    step_label = tool_group.step_label(name, args)
                    display_args = tool_group.display_args(name, args)
                    active_tool["arguments"] = display_args
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": display_args,
                            },
                            default=str,
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    tool_progress = ToolProgress()
                    build_task = asyncio.ensure_future(
                        tool_group.call(name, args, progress=tool_progress)
                    )
                    async for event in follow_tool(build_task, tc.id, tool_progress):
                        yield event
                    outcome = build_task.result()
                    result = outcome.result
                    args = display_args
                    if cancel_event is not None and cancel_event.is_set():
                        yield _cancelled_tool_end_yield(
                            tc.id,
                            name=name,
                            step_label=step_label,
                            request=args,
                            result=result,
                            step_start=step_start,
                            run_steps=run_steps,
                        )
                        elapsed_ms = (time.time() - start_time) * 1000
                        _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                        return
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": outcome.summary,
                            "execution_time_ms": round((time.time() - step_start) * 1000, 2),
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        outcome.summary,
                        run_steps[-1]["execution_time_ms"],
                        status=outcome.status,
                    )
                    for event in outcome.events:
                        yield "data: " + json.dumps(event, default=str) + "\n\n"
                    if outcome.finished_summary is not None:
                        finished_summary = outcome.finished_summary
                elif name == "list_workflows":
                    step_label = "Listing workflows..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    workflows = await get_workflows_for_user_with_inputs(db, user_id)
                    result = json.dumps({"count": len(workflows), "workflows": workflows})
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "execute_workflow":
                    workflow_id_str = args.get("workflow_id", "") or ""
                    step_label = "Running workflow..."
                    w = None
                    try:
                        wid = uuid.UUID(workflow_id_str)
                        w = await get_workflow_for_user(db, wid, user_id)
                        if w and w.name:
                            step_label = f'Running workflow "{w.name}"...'
                    except (ValueError, TypeError):
                        pass
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    inputs = dict(args.get("inputs") or {})
                    # Auto-inject attachment content into the matching workflow input field.
                    # The LLM only received metadata for images (no base64 in its context),
                    # so we inject the actual content here before execution.
                    sample_file_id = None
                    attachment = run_attachment(attachments, inputs)
                    if attachment is not None and attachment.kind == "file":
                        sample_file_id = attachment.file_id
                        # An image from Drive still reaches a workflow's image input as itself.
                        if w is not None:
                            image = await image_input(
                                db,
                                user_id,
                                file_id=attachment.file_id,
                                mime=attachment.mime,
                                field_keys=[f.key for f in extract_input_fields_from_workflow(w)],
                            )
                            if image is not None:
                                inputs[image[0]] = image[1]
                    elif attachment is not None and w is not None:
                        field_keys = [f.key for f in extract_input_fields_from_workflow(w)]
                        inject_key = _find_injection_field(field_keys, attachment.kind)
                        if inject_key:
                            inputs[inject_key] = attachment.injection_value()
                    tool_progress = ToolProgress()
                    run_task = asyncio.ensure_future(
                        run_execute_workflow_tool(
                            db,
                            user_id,
                            workflow_id_str,
                            inputs,
                            public_base_url,
                            cancel_event,
                            llm_session_id=trace_context.session_id if trace_context else None,
                            progress=tool_progress,
                            sample_file_id=sample_file_id,
                        )
                    )
                    async for event in follow_tool(run_task, tc.id, tool_progress):
                        yield event
                    result = run_task.result()
                    tool_request = {
                        "workflow_id": workflow_id_str,
                        "inputs": args.get("inputs") or {},
                    }
                    if cancel_event is not None and cancel_event.is_set():
                        yield _cancelled_tool_end_yield(
                            tc.id,
                            name=name,
                            step_label=step_label,
                            request=tool_request,
                            result=result,
                            step_start=step_start,
                            run_steps=run_steps,
                        )
                        elapsed_ms = (time.time() - start_time) * 1000
                        _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                        return
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": tool_request,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                    pending_review = _extract_pending_hitl_review_payload(result)
                    try:
                        workflow_created_payload = json.loads(result)
                    except json.JSONDecodeError:
                        workflow_created_payload = {}
                    if isinstance(workflow_created_payload, dict):
                        preview = workflow_created_payload.get("workflow_preview")
                        if isinstance(preview, dict):
                            yield (
                                "data: "
                                + json.dumps(
                                    {
                                        "type": "workflow_created",
                                        "workflow_id": preview.get("id"),
                                        "workflow_name": preview.get("name"),
                                        "workflow_description": preview.get("description"),
                                        "workflow_url": preview.get("url"),
                                        "nodes": preview.get("nodes") or [],
                                        "edges": preview.get("edges") or [],
                                    },
                                    default=str,
                                )
                                + "\n\n"
                            )
                    if pending_review:
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    **pending_review,
                                    "type": "workflow_pending",
                                    "kind": pending_review.get("kind") or "hitl",
                                }
                            )
                            + "\n\n"
                        )
                    try:
                        data = json.loads(result)
                        if isinstance(data, dict) and data.get("status") == "success":
                            outputs = data.get("outputs") or {}
                            node_results = data.get("node_results") or []
                            # Scan both outputs and node_results (Playwright screenshots live in node outputs)
                            to_scan: dict[str, Any] = {"outputs": outputs}
                            if node_results:
                                to_scan["node_results"] = node_results
                            images = _extract_images_from_outputs(to_scan)
                            if images:
                                yield f"data: {json.dumps({'type': 'tool_output', 'tool': name, 'images': images})}\n\n"
                    except (json.JSONDecodeError, TypeError):
                        pass
                elif name == "create_workflow":
                    if selected_credential is None:
                        result = json.dumps(
                            {
                                "status": "error",
                                "error": "No selected LLM credential is available",
                            }
                        )
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    "type": "tool_start",
                                    "id": tc.id,
                                    "name": name,
                                    "label": "Building a new workflow...",
                                    "args": args,
                                }
                            )
                            + "\n\n"
                        )
                        run_steps.append(
                            {
                                "label": "Building a new workflow...",
                                "tool": name,
                                "request": args,
                                "response_summary": _summarize_tool_result(name, result),
                                "execution_time_ms": 0,
                            }
                        )
                        yield _tool_end_yield(
                            tc.id,
                            run_steps[-1]["response_summary"],
                            run_steps[-1]["execution_time_ms"],
                            status="error",
                        )
                    else:
                        goal = str(args.get("goal") or "").strip() or last_user_message
                        inputs = args.get("inputs") if isinstance(args.get("inputs"), dict) else {}
                        choices = parse_credential_choices(args.get("credential_choices"))
                        table_choices = parse_data_table_choices(args.get("data_table_choices"))
                        step_label = "Building a new workflow..."
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    "type": "tool_start",
                                    "id": tc.id,
                                    "name": name,
                                    "label": step_label,
                                    "args": args,
                                }
                            )
                            + "\n\n"
                        )
                        step_start = time.time()
                        workflows = await get_workflows_for_user_with_inputs(db, user_id)
                        tool_progress = ToolProgress()
                        builder_task = asyncio.ensure_future(
                            create_and_run_generated_workflow_tool(
                                db=db,
                                user=user,
                                client=client,
                                model=model,
                                selected_credential=selected_credential,
                                selected_model=model,
                                goal=goal,
                                inputs=dict(inputs),
                                available_workflows=workflows,
                                public_base_url=public_base_url,
                                attachment=run_attachment(attachments, inputs),
                                cancel_event=cancel_event,
                                credential_choices=choices,
                                credential_mode=credential_mode,
                                data_table_choices=table_choices,
                                progress=tool_progress,
                                team_id=team_id,
                            )
                        )
                        async for event in follow_tool(builder_task, tc.id, tool_progress):
                            yield event
                        result = builder_task.result()
                        tool_request = {
                            "goal": goal,
                            "inputs": inputs,
                            "credential_choices": args.get("credential_choices") or [],
                            "data_table_choices": args.get("data_table_choices") or [],
                        }
                        if cancel_event is not None and cancel_event.is_set():
                            yield _cancelled_tool_end_yield(
                                tc.id,
                                name=name,
                                step_label=step_label,
                                request=tool_request,
                                result=result,
                                step_start=step_start,
                                run_steps=run_steps,
                            )
                            elapsed_ms = (time.time() - start_time) * 1000
                            _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                            return
                        step_ms = round((time.time() - step_start) * 1000, 2)
                        run_steps.append(
                            {
                                "label": step_label,
                                "tool": name,
                                "request": tool_request,
                                "response_summary": _summarize_tool_result(name, result),
                                "execution_time_ms": step_ms,
                            }
                        )
                        yield _tool_end_yield(
                            tc.id,
                            run_steps[-1]["response_summary"],
                            run_steps[-1]["execution_time_ms"],
                            status=_chat_tool_lifecycle_status(name, result),
                        )
                    try:
                        workflow_created_payload = json.loads(result)
                    except json.JSONDecodeError:
                        workflow_created_payload = {}
                    if isinstance(workflow_created_payload, dict):
                        preview = workflow_created_payload.get("workflow_preview")
                        if isinstance(preview, dict):
                            yield (
                                "data: "
                                + json.dumps(
                                    {
                                        "type": "workflow_created",
                                        "workflow_id": preview.get("id"),
                                        "workflow_name": preview.get("name"),
                                        "workflow_description": preview.get("description"),
                                        "workflow_url": preview.get("url"),
                                        "nodes": preview.get("nodes") or [],
                                        "edges": preview.get("edges") or [],
                                    },
                                    default=str,
                                )
                                + "\n\n"
                            )
                    pending_review = _extract_pending_hitl_review_payload(result)
                    if pending_review:
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    **pending_review,
                                    "type": "workflow_pending",
                                    "kind": pending_review.get("kind") or "hitl",
                                }
                            )
                            + "\n\n"
                        )
                    try:
                        data = json.loads(result)
                        execution = data.get("execution") if isinstance(data, dict) else {}
                        if isinstance(execution, dict) and execution.get("status") == "success":
                            outputs = execution.get("outputs") or {}
                            node_results = execution.get("node_results") or []
                            to_scan: dict[str, Any] = {"outputs": outputs}
                            if node_results:
                                to_scan["node_results"] = node_results
                            images = _extract_images_from_outputs(to_scan)
                            if images:
                                yield f"data: {json.dumps({'type': 'tool_output', 'tool': name, 'images': images})}\n\n"
                    except (json.JSONDecodeError, TypeError, AttributeError):
                        pass
                elif name == "edit_workflow":
                    if selected_credential is None:
                        result = json.dumps(
                            {
                                "status": "error",
                                "error": "No selected LLM credential is available",
                            }
                        )
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    "type": "tool_start",
                                    "id": tc.id,
                                    "name": name,
                                    "label": "Updating the workflow...",
                                    "args": args,
                                }
                            )
                            + "\n\n"
                        )
                        run_steps.append(
                            {
                                "label": "Updating the workflow...",
                                "tool": name,
                                "request": args,
                                "response_summary": _summarize_tool_result(name, result),
                                "execution_time_ms": 0,
                            }
                        )
                        yield _tool_end_yield(
                            tc.id,
                            run_steps[-1]["response_summary"],
                            run_steps[-1]["execution_time_ms"],
                            status="error",
                        )
                    else:
                        workflow_id_str = str(args.get("workflow_id") or "").strip()
                        instructions = (
                            str(args.get("instructions") or "").strip() or last_user_message
                        )
                        inputs = args.get("inputs") if isinstance(args.get("inputs"), dict) else {}
                        choices = parse_credential_choices(args.get("credential_choices"))
                        table_choices = parse_data_table_choices(args.get("data_table_choices"))
                        step_label = "Updating the workflow..."
                        try:
                            wid = uuid.UUID(workflow_id_str)
                            w = await get_workflow_for_user(db, wid, user_id)
                            if w and w.name:
                                step_label = f'Editing workflow "{w.name}"...'
                        except (ValueError, TypeError):
                            pass
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    "type": "tool_start",
                                    "id": tc.id,
                                    "name": name,
                                    "label": step_label,
                                    "args": args,
                                }
                            )
                            + "\n\n"
                        )
                        step_start = time.time()
                        workflows = await get_workflows_for_user_with_inputs(db, user_id)
                        tool_progress = ToolProgress()
                        builder_task = asyncio.ensure_future(
                            edit_and_run_generated_workflow_tool(
                                db=db,
                                user=user,
                                client=client,
                                model=model,
                                selected_credential=selected_credential,
                                selected_model=model,
                                workflow_id=workflow_id_str,
                                instructions=instructions,
                                inputs=dict(inputs),
                                available_workflows=workflows,
                                public_base_url=public_base_url,
                                attachment=run_attachment(attachments, inputs),
                                cancel_event=cancel_event,
                                credential_choices=choices,
                                credential_mode=credential_mode,
                                data_table_choices=table_choices,
                                progress=tool_progress,
                            )
                        )
                        async for event in follow_tool(builder_task, tc.id, tool_progress):
                            yield event
                        result = builder_task.result()
                        tool_request = {
                            "workflow_id": workflow_id_str,
                            "instructions": instructions,
                            "inputs": inputs,
                            "credential_choices": args.get("credential_choices") or [],
                            "data_table_choices": args.get("data_table_choices") or [],
                        }
                        if cancel_event is not None and cancel_event.is_set():
                            yield _cancelled_tool_end_yield(
                                tc.id,
                                name=name,
                                step_label=step_label,
                                request=tool_request,
                                result=result,
                                step_start=step_start,
                                run_steps=run_steps,
                            )
                            elapsed_ms = (time.time() - start_time) * 1000
                            _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                            return
                        step_ms = round((time.time() - step_start) * 1000, 2)
                        run_steps.append(
                            {
                                "label": step_label,
                                "tool": name,
                                "request": tool_request,
                                "response_summary": _summarize_tool_result(name, result),
                                "execution_time_ms": step_ms,
                            }
                        )
                        yield _tool_end_yield(
                            tc.id,
                            run_steps[-1]["response_summary"],
                            run_steps[-1]["execution_time_ms"],
                            status=_chat_tool_lifecycle_status(name, result),
                        )
                    try:
                        workflow_created_payload = json.loads(result)
                    except json.JSONDecodeError:
                        workflow_created_payload = {}
                    if isinstance(workflow_created_payload, dict):
                        preview = workflow_created_payload.get("workflow_preview")
                        if isinstance(preview, dict):
                            yield (
                                "data: "
                                + json.dumps(
                                    {
                                        "type": "workflow_created",
                                        "workflow_id": preview.get("id"),
                                        "workflow_name": preview.get("name"),
                                        "workflow_description": preview.get("description"),
                                        "workflow_url": preview.get("url"),
                                        "nodes": preview.get("nodes") or [],
                                        "edges": preview.get("edges") or [],
                                    },
                                    default=str,
                                )
                                + "\n\n"
                            )
                    pending_review = _extract_pending_hitl_review_payload(result)
                    if pending_review:
                        yield (
                            "data: "
                            + json.dumps(
                                {
                                    **pending_review,
                                    "type": "workflow_pending",
                                    "kind": pending_review.get("kind") or "hitl",
                                }
                            )
                            + "\n\n"
                        )
                    try:
                        data = json.loads(result)
                        execution = data.get("execution") if isinstance(data, dict) else {}
                        if isinstance(execution, dict) and execution.get("status") == "success":
                            outputs = execution.get("outputs") or {}
                            node_results = execution.get("node_results") or []
                            to_scan: dict[str, Any] = {"outputs": outputs}
                            if node_results:
                                to_scan["node_results"] = node_results
                            images = _extract_images_from_outputs(to_scan)
                            if images:
                                yield f"data: {json.dumps({'type': 'tool_output', 'tool': name, 'images': images})}\n\n"
                    except (json.JSONDecodeError, TypeError, AttributeError):
                        pass
                elif name == "resolve_hitl_review":
                    step_label = "Resolving human review..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = await resolve_hitl_review_tool(
                        db,
                        user_id,
                        action=str(args.get("action") or ""),
                        request_id=str(args.get("request_id") or "").strip() or None,
                        review_url=str(args.get("review_url") or "").strip() or None,
                        edited_text=str(args.get("edited_text") or "").strip() or None,
                        refusal_reason=str(args.get("refusal_reason") or "").strip() or None,
                        note=str(args.get("note") or "").strip() or None,
                        choice=str(args.get("choice") or "").strip() or None,
                        values=args.get("values") if isinstance(args.get("values"), dict) else None,
                        conversation_id=trace_context.session_id if trace_context else None,
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "wait_for_execution_update":
                    execution_history_id = str(args.get("execution_history_id") or "").strip()
                    interval_seconds_raw = args.get("interval_seconds")
                    max_checks_raw = args.get("max_checks")
                    interval_seconds = (
                        interval_seconds_raw if isinstance(interval_seconds_raw, int) else 5
                    )
                    max_checks = max_checks_raw if isinstance(max_checks_raw, int) else 5
                    step_label = "Waiting for workflow update..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = await wait_for_execution_update_tool(
                        db,
                        user_id,
                        execution_history_id=execution_history_id,
                        interval_seconds=interval_seconds,
                        max_checks=max_checks,
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                "execution_history_id": execution_history_id,
                                "interval_seconds": interval_seconds,
                                "max_checks": max_checks,
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_workflow_definition":
                    workflow_id_str = args.get("workflow_id", "") or ""
                    full_details = bool(args.get("full_details", False))
                    step_label = "Reading workflow content..."
                    try:
                        wid = uuid.UUID(workflow_id_str)
                        w = await get_workflow_for_user(db, wid, user_id)
                        if w and w.name:
                            step_label = f'Reading "{w.name}" content...'
                    except (ValueError, TypeError):
                        pass
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = await get_workflow_definition_tool(
                        db,
                        user_id,
                        workflow_id_str,
                        full_details=full_details,
                        node_ids=args.get("node_ids"),
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                "workflow_id": workflow_id_str,
                                "full_details": full_details,
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in ("get_analytics_stats", "get_analytics_breakdown"):
                    is_breakdown = name == "get_analytics_breakdown"
                    workflow_id_str = args.get("workflow_id") or ""
                    time_range = args.get("time_range") or ("7d" if is_breakdown else "24h")
                    wid: uuid.UUID | None = None
                    if workflow_id_str:
                        try:
                            wid = uuid.UUID(workflow_id_str)
                        except (ValueError, TypeError):
                            wid = None
                    step_label = (
                        "Finding where workflows fail and slow down..."
                        if is_breakdown
                        else "Fetching analytics..."
                    )
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    if is_breakdown:
                        breakdown = await compute_analytics_breakdown(db, user_id, wid, time_range)
                        result = json.dumps(asdict(breakdown), default=str)
                    else:
                        stats = await compute_analytics_stats(db, user_id, wid, time_range)
                        result = json.dumps(stats.model_dump(), default=str)
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                "workflow_id": workflow_id_str or None,
                                "time_range": time_range,
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == LLM_USAGE_TOOL_NAME:
                    step_label = LLM_USAGE_TOOL_LABEL
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await call_llm_usage_tool(db, user, args))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in ("list_alerts", "get_alert_detail", "get_alert_events"):
                    step_label = {
                        "list_alerts": "Reading alerts...",
                        "get_alert_detail": "Reading alert configuration...",
                        "get_alert_events": "Reading alert firings...",
                    }[name]
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    alert_handler = {
                        "list_alerts": handle_list_alerts,
                        "get_alert_detail": handle_get_alert_detail,
                        "get_alert_events": handle_get_alert_events,
                    }[name]
                    result = json.dumps(await alert_handler(db, user, args), default=str)
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_recent_executions":
                    time_range = args.get("time_range") or "24h"
                    limit_raw = args.get("limit")
                    limit = 30
                    if isinstance(limit_raw, int) and 1 <= limit_raw <= 50:
                        limit = limit_raw
                    since_hours = RECENT_EXECUTIONS_SINCE_HOURS.get(time_range, 24)
                    step_label = "Listing recent executions..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    executions = await get_recent_executions_for_user(
                        db, user_id, limit=limit, since_hours=since_hours
                    )
                    encrypted_skipped = await count_encrypted_recent_executions_for_user(
                        db, user_id, since_hours=since_hours
                    )
                    result = json.dumps(
                        {
                            "executions": executions,
                            "encrypted_runs_skipped": encrypted_skipped,
                        },
                        default=str,
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {"time_range": time_range, "limit": limit},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_workflow_run_history":
                    run_history_execution_id = str(args.get("execution_id") or "").strip()
                    step_label = (
                        "Reading run details..."
                        if run_history_execution_id
                        else "Reading workflow run history..."
                    )
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(
                        await get_workflow_run_history(db, user_id, args), default=str
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                key: args.get(key)
                                for key in (
                                    "workflow_id",
                                    "execution_id",
                                    "time_range",
                                    "status",
                                    "limit",
                                    "offset",
                                )
                                if args.get(key) not in (None, "")
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == EDIT_HISTORY_TOOL_NAME:
                    step_label = "Reading workflow edit history..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await get_workflow_edit_history(db, user_id, args))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                key: args.get(key)
                                for key in ("workflow_id", "limit", "offset")
                                if args.get(key) not in (None, "")
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_active_executions":
                    step_label = "Checking running workflows..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    try:
                        overview = await build_active_execution_overview(
                            db, user_id, public_base_url
                        )
                        result = json.dumps(overview, default=str)
                    except Exception as e:
                        logger.exception("get_active_executions failed")
                        result = json.dumps({"error": str(e)})
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "search_documentation":
                    query = args.get("query", "") or ""
                    step_label = "Searching documentation..."
                    if query:
                        step_label = f'Searching docs for "{query[:40]}{"..." if len(query) > 40 else ""}"...'
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    try:
                        from app.services.doc_index import DocIndexService

                        svc = DocIndexService.get_instance()
                        results = svc.search(query, top_k=5)
                        result = json.dumps({"results": results}, default=str)
                    except Exception as e:
                        logger.exception("search_documentation failed")
                        result = json.dumps({"error": str(e)})
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {"query": query},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_global_variables":
                    var_name = args.get("name") or None
                    if isinstance(var_name, str) and not var_name.strip():
                        var_name = None
                    step_label = "Querying global variables..."
                    if var_name:
                        step_label = f'Getting variable "{var_name}"...'
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = await get_global_variables_tool(db, user_id, name=var_name)
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {"name": var_name} if var_name else {},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_teams":
                    team_name_filter = args.get("team_name") or None
                    if isinstance(team_name_filter, str) and not team_name_filter.strip():
                        team_name_filter = None
                    step_label = "Listing teams..."
                    if team_name_filter:
                        step_label = f'Searching teams for "{team_name_filter[:30]}..."'
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = await get_teams_tool(db, user_id, team_name=team_name_filter)
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": (
                                {"team_name": team_name_filter} if team_name_filter else {}
                            ),
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "get_schedule_events":
                    view_window = args.get("view_window")
                    if isinstance(view_window, str):
                        view_window = view_window.strip().lower()
                    reference_date_str = args.get("reference_date")
                    if isinstance(reference_date_str, str) and not reference_date_str.strip():
                        reference_date_str = None
                    start_iso = args.get("start_iso")
                    end_iso = args.get("end_iso")
                    raw_include = args.get("include_shared", True)
                    if isinstance(raw_include, bool):
                        include_shared = raw_include
                    elif isinstance(raw_include, str):
                        include_shared = raw_include.strip().lower() in ("1", "true", "yes")
                    else:
                        include_shared = True
                    step_label = "Loading scheduled runs..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    try:
                        tz = get_configured_timezone()
                        range_start, range_end = resolve_schedule_tool_range(
                            view_window if isinstance(view_window, str) else None,
                            str(reference_date_str) if reference_date_str else None,
                            str(start_iso).strip() if start_iso else None,
                            str(end_iso).strip() if end_iso else None,
                            tz,
                        )
                        schedule_resp = await fetch_schedule_events_for_user(
                            db,
                            user,
                            range_start,
                            range_end,
                            include_shared,
                        )
                        result = json.dumps(
                            {
                                "events": [e.model_dump(mode="json") for e in schedule_resp.events],
                                "total": schedule_resp.total,
                                "range_start": range_start.isoformat(),
                                "range_end": range_end.isoformat(),
                                "include_shared": include_shared,
                            },
                            default=str,
                        )
                    except ValueError as err:
                        result = json.dumps({"error": str(err)})
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {
                                "view_window": view_window,
                                "reference_date": reference_date_str,
                                "start_iso": start_iso,
                                "end_iso": end_iso,
                                "include_shared": include_shared,
                            },
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "list_data_tables":
                    step_label = "Checking data tables..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await list_data_tables_for_chat(db, user_id))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": {},
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name == "create_data_table":
                    step_label = "Creating data table..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(
                        await create_data_table_for_chat(
                            db,
                            user,
                            name=args.get("name"),
                            description=args.get("description"),
                            columns=args.get("columns"),
                        )
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in BOARD_TOOL_NAMES:
                    step_label = board_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    # A board the chat creates maps cards with the chat's own model.
                    chat_llm = (selected_credential.id, model) if selected_credential else None
                    result = json.dumps(
                        await call_board_tool(db, user, name, args, public_base_url, chat_llm)
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        step_ms,
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in USER_MEMORY_TOOL_NAMES:
                    step_label = user_memory_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(
                        await call_user_memory_tool(db, user, name, args, source="chat")
                    )
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        step_ms,
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in DATA_TABLE_TOOL_NAMES:
                    step_label = data_table_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await call_data_table_tool(db, user, name, args))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        step_ms,
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in FOLDER_TOOL_NAMES:
                    step_label = folder_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await call_folder_tool(db, user, name, args))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        step_ms,
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in KNOWLEDGE_BASE_TOOL_NAMES:
                    step_label = knowledge_base_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps(await call_knowledge_base_tool(db, user, name, args))
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        step_ms,
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in DASHBOARD_TOOL_NAMES:
                    step_label = dashboard_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    dashboard_result = await call_dashboard_tool(
                        db,
                        user,
                        name,
                        args,
                        public_base_url,
                        can_build=_can_build_dashboards(build),
                        team_id=build.team_id if build is not None else None,
                    )
                    result = json.dumps(dashboard_result)
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    for event in dashboard_change_events(name, dashboard_result):
                        yield "data: " + json.dumps(event) + "\n\n"
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                elif name in DASHBOARD_BUILD_TOOL_NAMES:
                    step_label = dashboard_build_tool_label(name)
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    tool_progress = ToolProgress()
                    widget_task = asyncio.ensure_future(
                        call_dashboard_build_tool(
                            db,
                            user,
                            name,
                            args,
                            public_base_url,
                            can_build=_can_build_dashboards(build),
                            llm=WidgetModel(
                                credential=selected_credential,
                                model=model,
                                session_id=_turn_session_id(trace_context, build),
                            ),
                            progress=tool_progress,
                        )
                    )
                    async for event in follow_tool(widget_task, tc.id, tool_progress):
                        yield event
                    result = json.dumps(widget_task.result())
                    if cancel_event is not None and cancel_event.is_set():
                        yield _cancelled_tool_end_yield(
                            tc.id,
                            name=name,
                            step_label=step_label,
                            request=args,
                            result=result,
                            step_start=step_start,
                            run_steps=run_steps,
                        )
                        elapsed_ms = (time.time() - start_time) * 1000
                        _record_dashboard_run("cancelled", round(elapsed_ms, 2))
                        return
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                else:
                    step_label = f"Running {name}..."
                    yield (
                        "data: "
                        + json.dumps(
                            {
                                "type": "tool_start",
                                "id": tc.id,
                                "name": name,
                                "label": step_label,
                                "args": args,
                            }
                        )
                        + "\n\n"
                    )
                    step_start = time.time()
                    result = json.dumps({"error": f"Unknown tool: {name}"})
                    step_ms = round((time.time() - step_start) * 1000, 2)
                    run_steps.append(
                        {
                            "label": step_label,
                            "tool": name,
                            "request": args,
                            "response_summary": _summarize_tool_result(name, result),
                            "execution_time_ms": step_ms,
                        }
                    )
                    yield _tool_end_yield(
                        tc.id,
                        run_steps[-1]["response_summary"],
                        run_steps[-1]["execution_time_ms"],
                        status=_chat_tool_lifecycle_status(name, result),
                    )
                tool_steps = run_steps[steps_before_tool:]
                content_for_llm = _sanitize_tool_result_for_llm(result, name)
                trace_tools.append(
                    {
                        "tool_call_id": tc.id,
                        "name": name,
                        "arguments": args,
                        "status": _chat_tool_lifecycle_status(name, result),
                        "start_ms": _offset_ms(tool_started),
                        "elapsed_ms": float(tool_steps[-1]["execution_time_ms"])
                        if tool_steps
                        else round((time.time() - tool_started) * 1000, 2),
                        # Size only: the Traces view splits the next prompt's growth between
                        # tools by how much each returned, without keeping the result itself.
                        "result_chars": len(content_for_llm),
                    }
                )
                active_tool = None
                answer = {"role": "tool", "content": content_for_llm, "tool_call_id": tc.id}
                messages_to_use.append(answer)
                if journal is not None:
                    await journal.add(answer)
            truncated_rounds = truncated_rounds + 1 if round_truncated else 0
            if truncated_rounds >= MAX_TRUNCATED_TOOL_TURNS:
                cut_error = (
                    f"The model reached its output token limit in {truncated_rounds} tool-calling "
                    "rounds in a row, so their tool calls were not run. Ask for a smaller step, or "
                    "use a model with a larger output limit."
                )
                elapsed_ms = (time.time() - start_time) * 1000
                _record_dashboard_run("error", round(elapsed_ms, 2), trace_error=cut_error)
                yield f"data: {json.dumps({'type': 'error', 'message': cut_error})}\n\n"
                return
            if finished_summary is not None:
                # finish ends the turn: its summary is the reply, the Verified card shows it.
                if build is not None:
                    finished_summary += await build.closing_question(finished_summary)
                response_parts.append(finished_summary)
                yield f"data: {json.dumps({'type': 'content', 'text': finished_summary})}\n\n"
                elapsed_ms = (time.time() - start_time) * 1000
                _record_dashboard_run("success", round(elapsed_ms, 2))
                yield f"data: {json.dumps({'type': 'done'})}\n\n"
                return

        elapsed_ms = (time.time() - start_time) * 1000
        _record_dashboard_run("error", round(elapsed_ms, 2), trace_error="Too many tool rounds")
        yield f"data: {json.dumps({'type': 'error', 'message': 'Too many tool rounds'})}\n\n"
    except Exception as e:
        if cancel_event is not None and cancel_event.is_set():
            elapsed_ms = (time.time() - start_time) * 1000
            _record_dashboard_run("cancelled", round(elapsed_ms, 2))
            return
        logger.exception("Dashboard chat stream failed")
        elapsed_ms = (time.time() - start_time) * 1000
        _record_dashboard_run("error", round(elapsed_ms, 2), trace_error=str(e))
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
    finally:
        _record_dashboard_run("cancelled", round((time.time() - start_time) * 1000, 2))


async def stream_llm_response(
    client: OpenAI,
    model: str,
    system_prompt: str,
    messages: list[dict],
    provider: str,
    trace_context: LLMTraceContext | None = None,
    run_type: str | None = None,
) -> AsyncGenerator[str, None]:
    """Stream assistant responses while optionally recording a trace and run history."""
    all_messages = [{"role": "system", "content": system_prompt}]
    all_messages.extend(messages)

    is_reasoning = is_reasoning_model(model)

    kwargs = {
        "model": model,
        "messages": all_messages,
        "stream": True,
        "stream_options": {"include_usage": True},
    }

    if not is_reasoning:
        kwargs["temperature"] = 0.1

    trace_request = {**kwargs, "messages": all_messages}
    response_parts: list[str] = []
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None
    start_time = time.time()

    try:
        stream = completion_caller(client, model)(**kwargs)

        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                content = chunk.choices[0].delta.content
                response_parts.append(content)
                yield f"data: {json.dumps({'type': 'content', 'text': content})}\n\n"
            if chunk.usage:
                prompt_tokens = chunk.usage.prompt_tokens
                completion_tokens = chunk.usage.completion_tokens
                total_tokens = chunk.usage.total_tokens

        elapsed_ms = (time.time() - start_time) * 1000
        if trace_context:
            record_llm_trace(
                context=trace_context,
                request_type="chat.completions.stream",
                request=trace_request,
                response={"text": "".join(response_parts), "model": model},
                model=model,
                provider=provider,
                error=None,
                elapsed_ms=round(elapsed_ms, 2),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )
        if run_type and trace_context:
            record_run_history(
                user_id=trace_context.user_id,
                run_type=run_type,
                workflow_id=trace_context.workflow_id,
                inputs={"message": messages[-1].get("content", "") if messages else ""},
                outputs={"text": "".join(response_parts)},
                status="success",
                execution_time_ms=round(elapsed_ms, 2),
                trigger_source=trace_context.source,
            )

        yield f"data: {json.dumps({'type': 'done'})}\n\n"

    except Exception as e:
        elapsed_ms = (time.time() - start_time) * 1000
        if trace_context:
            record_llm_trace(
                context=trace_context,
                request_type="chat.completions.stream",
                request=trace_request,
                response={"text": "".join(response_parts), "model": model},
                model=model,
                provider=provider,
                error=str(e),
                elapsed_ms=round(elapsed_ms, 2),
            )
        if run_type and trace_context:
            record_run_history(
                user_id=trace_context.user_id,
                run_type=run_type,
                workflow_id=trace_context.workflow_id,
                inputs={"message": messages[-1].get("content", "") if messages else ""},
                outputs={"text": "".join(response_parts)},
                status="error",
                execution_time_ms=round(elapsed_ms, 2),
                trigger_source=trace_context.source,
            )
        yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"


async def _stream_sse_with_keepalive(
    source: AsyncGenerator[str, None],
    *,
    keepalive_seconds: float,
) -> AsyncGenerator[str, None]:
    """Forward SSE chunks from a sync-backed generator while sending idle keepalives."""
    queue: asyncio.Queue[str | Exception | None] = asyncio.Queue()
    loop = asyncio.get_running_loop()

    async def consume_source() -> None:
        try:
            async for chunk in source:
                loop.call_soon_threadsafe(queue.put_nowait, chunk)
        except Exception as exc:
            loop.call_soon_threadsafe(queue.put_nowait, exc)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, None)

    def run_source() -> None:
        asyncio.run(consume_source())

    Thread(target=run_source, daemon=True).start()

    while True:
        try:
            item = await asyncio.wait_for(queue.get(), timeout=keepalive_seconds)
        except TimeoutError:
            yield ": keepalive\n\n"
            continue

        if item is None:
            break
        if isinstance(item, Exception):
            raise item
        yield item


@router.post("/analyze-workflow")
async def analyze_workflow_stream(
    request: AnalyzeWorkflowRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    credential = await get_credential_for_user(request.credential_id, current_user, db)
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    config = decrypt_config(credential.encrypted_config)

    workflow_id = None
    if request.current_workflow:
        wf_id = request.current_workflow.get("id")
        if wf_id:
            workflow_id = uuid.UUID(wf_id) if isinstance(wf_id, str) else wf_id

    system_prompt = WORKFLOW_ANALYZE_SYSTEM_PROMPT
    if request.current_workflow:
        wf_summary = json.dumps(request.current_workflow, ensure_ascii=False)
        system_prompt += f"\n\nWorkflow:\n```json\n{wf_summary}\n```"
        has_alert_configured = await _workflow_has_alert(db, current_user, workflow_id)
        run_history_encrypted, is_shared = await _workflow_privacy_context(db, workflow_id)
        analysis_context = _build_workflow_analysis_context(
            request.current_workflow,
            has_alert_configured,
            await _workflow_has_agent_suite(db, current_user, workflow_id),
            run_history_encrypted=run_history_encrypted,
            is_shared=is_shared,
        )
        system_prompt += (
            "\n\nanalysisContext:\n```json\n"
            + json.dumps(analysis_context, ensure_ascii=False)
            + "\n```"
        )
    system_prompt = _append_execution_log_to_prompt(system_prompt, request.execution_log)

    trace_context = LLMTraceContext(
        user_id=current_user.id,
        credential_id=credential.id,
        workflow_id=workflow_id,
        node_label="Workflow Analyze",
        source="workflow_analyze",
    )
    client, provider, model, trace_context = resolve_model_binding(
        credential,
        config,
        request.model,
        trace_context=trace_context,
        system_prompt=system_prompt,
        message="Analyze this workflow.",
    )

    messages = [{"role": "user", "content": "Analyze this workflow."}]
    assistant_stream = stream_llm_response(
        client,
        model,
        system_prompt,
        messages,
        provider,
        trace_context,
        run_type="workflow_assistant",
    )

    return StreamingResponse(
        _stream_sse_with_keepalive(
            assistant_stream,
            keepalive_seconds=WORKFLOW_ASSISTANT_SSE_KEEPALIVE_SECONDS,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


def _workflow_names(available_workflows: list[dict] | None) -> dict[str, str]:
    """Map workflow ids to names so a YOLO step can say which workflow it runs."""
    names: dict[str, str] = {}
    for item in available_workflows or []:
        if isinstance(item, dict) and item.get("id"):
            names[str(item["id"])] = str(item.get("name") or "")
    return names


async def _assistant_messages(
    db: AsyncSession, user_id: uuid.UUID, request: AIAssistantRequest
) -> tuple[list[dict], dict[uuid.UUID, str]]:
    """The conversation as the model gets it, and the attached Drive files it may open.

    A file of the new message must be the user's to open. One of an earlier message can be gone
    by now: its message keeps the reference, and the file no longer opens.
    """
    described: dict[uuid.UUID, FileAttachment | None] = {}

    async def message(content: str, attachments: list[FileAttachment], *, new: bool) -> dict:
        shown: list[FileAttachment] = []
        for attachment in attachments:
            file_id = attachment.file_id if attachment.kind == "file" else None
            if file_id is None:
                shown.append(attachment)
                continue
            if file_id not in described:
                access = await get_accessible_file(db, file_id, user_id)
                described[file_id] = access and FileAttachment(
                    name=access.file.filename,
                    kind="file",
                    file_id=file_id,
                    size=access.file.size_bytes,
                    mime=access.file.mime_type,
                )
            if described[file_id] is None and new:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
            shown.append(described[file_id] or attachment)
        return _build_user_message(content, shown)

    messages: list[dict] = []
    for entry in request.conversation_history or []:
        attachments = entry.get("attachments")
        plain = {key: value for key, value in entry.items() if key != "attachments"}
        if attachments and entry.get("role") == "user":
            plain = await message(str(entry.get("content") or ""), attachments, new=False)
        messages.append(plain)
    messages.append(await message(request.message, request.attachments, new=True))
    files = {file_id: file.name for file_id, file in described.items() if file is not None}
    return messages, files


def _assistant_tools_response(
    *,
    http_request: Request,
    db: AsyncSession,
    user: User,
    client: OpenAI,
    model: str,
    provider: str,
    system_prompt: str,
    messages: list[dict],
    session_id: str,
    workflow_id: uuid.UUID | None,
    available_workflows: list[dict] | None,
    trace_context: LLMTraceContext | None,
    use_yolo: bool,
    files: AssistantFileTools | None,
) -> StreamingResponse:
    """Stream a turn with tools: YOLO mode may run the user's other workflows, and a
    conversation with attached files may read them."""
    cancel_event = Event()
    public_base_url = build_public_base_url(http_request)

    async def run_other_workflow(target_id: str, inputs: dict[str, Any]) -> YoloToolOutcome:
        result = await run_execute_workflow_tool(
            db=db,
            user_id=user.id,
            workflow_id_str=target_id,
            inputs=inputs,
            public_base_url=public_base_url,
            cancel_event=cancel_event,
            llm_session_id=session_id,
            trigger_source=YOLO_TRIGGER_SOURCE,
        )
        return YoloToolOutcome(
            llm_content=_sanitize_tool_result_for_llm(result, "execute_workflow"),
            summary=_summarize_tool_result("execute_workflow", result),
            status=_chat_tool_lifecycle_status("execute_workflow", result),
        )

    turn = stream_yolo_assistant_turn(
        client=client,
        model=model,
        provider=provider,
        system_prompt=system_prompt,
        messages=messages,
        run_workflow=run_other_workflow if use_yolo else None,
        workflow_names=_workflow_names(available_workflows),
        editing_workflow_id=str(workflow_id) if workflow_id else None,
        cancel_event=cancel_event,
        trace_context=trace_context,
        files=files,
    )
    return StreamingResponse(
        stream_until_disconnect(
            turn,
            is_disconnected=http_request.is_disconnected,
            cancel_event=cancel_event,
            keepalive_seconds=WORKFLOW_ASSISTANT_SSE_KEEPALIVE_SECONDS,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/workflow-assistant")
async def workflow_assistant_stream(
    http_request: Request,
    request: AIAssistantRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    credential = await get_credential_for_user(request.credential_id, current_user, db)

    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    config = decrypt_config(credential.encrypted_config)
    session_id = str(request.conversation_id or uuid.uuid4())
    use_yolo = request.yolo_mode and not request.ask_mode

    node_templates = await template_service.list_node_templates(db, current_user, None)
    node_template_payload = [
        {
            "id": str(t.id),
            "name": t.name,
            "description": t.description,
            "tags": list(t.tags or []),
            "node_type": t.node_type,
            "node_data": dict(t.node_data or {}),
        }
        for t in node_templates
    ]

    if request.ask_mode:
        system_prompt = CANVAS_ASK_SYSTEM_PROMPT
        if request.current_workflow:
            wf_summary = json.dumps(request.current_workflow, ensure_ascii=False)
            system_prompt += f"\n\nCurrent workflow context:\n```json\n{wf_summary}\n```"
        if node_template_payload:
            names_block = "\n".join(
                f"- {x['name']} ({x['node_type']})" for x in node_template_payload[:50]
            )
            system_prompt += (
                "\n\nNode templates available in the editor palette (Templates section):\n"
                + names_block
                + "\n"
            )
    else:
        system_prompt = build_assistant_prompt(
            request.current_workflow,
            request.available_workflows,
            current_user.user_rules,
            available_node_templates=node_template_payload,
            installed_plugins=await _load_installed_plugins(db),
            credentials_prompt=await build_credentials_prompt(
                db, current_user.id, CredentialPromptMode.ASK_AND_CREATE
            ),
            data_tables_prompt=await build_data_tables_prompt(
                db, current_user.id, DataTablePromptMode.ASK
            ),
        )
        system_prompt += await knowledge_bases_prompt_block(
            db, current_user.id, chat_tools_available=False
        )
        system_prompt += knowledge_base_clarification_prompt(allow_create=True)

    if is_dashboard_widget_workflow(request.current_workflow):
        system_prompt += DASHBOARD_WIDGET_PROMPT_HINT

    if use_yolo:
        system_prompt += YOLO_PROTOCOL_PROMPT

    if not request.ask_mode:
        system_prompt += canvas_patch_prompt(request.current_workflow)

    node_edit_prompt = build_node_edit_prompt(
        request.current_workflow,
        request.target_node_id,
        ask_mode=request.ask_mode,
        node_doc=read_node_doc(request.target_node_doc) if request.target_node_id else None,
    )
    system_prompt += node_edit_prompt
    is_node_edit = bool(node_edit_prompt) and not request.ask_mode

    messages, attached_files = await _assistant_messages(db, current_user.id, request)
    file_tools: AssistantFileTools | None = None
    if attached_files:
        file_tools = AssistantFileTools(
            user=current_user, conversation_id=uuid.UUID(session_id), files=attached_files
        )
        system_prompt += file_tools.instructions()

    system_prompt = _append_execution_log_to_prompt(system_prompt, request.execution_log)

    logger.debug(
        "AI assistant request model=%s ask_mode=%s prompt_chars=%d",
        request.model,
        request.ask_mode,
        len(system_prompt),
    )

    workflow_id = None
    if request.current_workflow:
        wf_id = request.current_workflow.get("id")
        if wf_id:
            workflow_id = uuid.UUID(wf_id) if isinstance(wf_id, str) else wf_id

    trace_context = LLMTraceContext(
        session_id=session_id,
        user_id=current_user.id,
        credential_id=credential.id,
        workflow_id=workflow_id,
        node_label=(
            YOLO_TRACE_NODE_LABEL
            if use_yolo
            else NODE_EDIT_TRACE_NODE_LABEL
            if is_node_edit
            else ("AI Ask" if request.ask_mode else "AI Builder")
        ),
        source="assistant",
    )
    # A Model Router decision is a blocking model call; keep it off the event loop.
    client, provider, model, trace_context = await asyncio.to_thread(
        resolve_model_binding,
        credential,
        config,
        request.model,
        session_id=session_id,
        trace_context=trace_context,
        system_prompt=system_prompt,
        message=request.message,
    )

    if use_yolo or file_tools is not None:
        return _assistant_tools_response(
            http_request=http_request,
            db=db,
            user=current_user,
            client=client,
            model=model,
            provider=provider,
            system_prompt=system_prompt,
            messages=messages,
            session_id=session_id,
            workflow_id=workflow_id,
            available_workflows=request.available_workflows,
            trace_context=trace_context,
            use_yolo=use_yolo,
            files=file_tools,
        )

    assistant_stream = stream_llm_response(
        client,
        model,
        system_prompt,
        messages,
        provider,
        trace_context,
        run_type="workflow_assistant",
    )

    return StreamingResponse(
        _stream_sse_with_keepalive(
            assistant_stream,
            keepalive_seconds=WORKFLOW_ASSISTANT_SSE_KEEPALIVE_SECONDS,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/dashboard-chat")
async def dashboard_chat_stream(
    http_request: Request,
    request: DashboardChatRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    credential = await get_credential_for_user(request.credential_id, current_user, db)
    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )
    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    config = decrypt_config(credential.encrypted_config)
    session_id = str(request.conversation_id or uuid.uuid4())

    history = request.conversation_history or []
    if len(history) > MAX_DASHBOARD_CHAT_HISTORY:
        history = history[-MAX_DASHBOARD_CHAT_HISTORY:]
    messages: list[dict] = list(history)
    attachments = request.requested_attachments()
    messages.append(_build_user_message(request.message, attachments))

    trace_context = LLMTraceContext(
        session_id=session_id,
        user_id=current_user.id,
        credential_id=credential.id,
        workflow_id=None,
        node_label=_get_dashboard_chat_node_label(request.chat_surface),
        source="dashboard_chat",
    )

    workflows = await get_workflows_for_user_with_inputs(db, current_user.id)
    workflows_block = _format_workflows_for_prompt(workflows)

    system_prompt = DASHBOARD_CHAT_SYSTEM_PROMPT
    if workflows_block:
        system_prompt = (
            system_prompt
            + "\n\nAvailable workflows (always check these first when user asks for information):\n"
            + workflows_block
        )
    system_prompt += await knowledge_bases_prompt_block(db, current_user.id)
    system_prompt += knowledge_base_clarification_prompt(allow_create=True)
    system_prompt += await build_credentials_prompt(
        db, current_user.id, CredentialPromptMode.ASK_AND_CREATE
    )
    work = await ChatWorkTools.load(db, current_user)
    if work is not None:
        system_prompt += work.prompt_block()
    if request.user_rules and request.user_rules.strip():
        system_prompt = (
            system_prompt
            + "\n\nUser preferences / custom instructions (follow these when relevant):\n"
            + request.user_rules.strip()
        )
    if request.client_local_datetime and request.client_local_datetime.strip():
        system_prompt = (
            system_prompt
            + "\n\nCurrent user local date and time: "
            + request.client_local_datetime.strip()
        )
    if attachments:
        system_prompt = system_prompt + "\n\n" + _ATTACHMENT_ROUTING_INSTRUCTIONS

    # A Model Router decision is a blocking model call; keep it off the event loop.
    client, provider, model, trace_context = await asyncio.to_thread(
        resolve_model_binding,
        credential,
        config,
        request.model,
        session_id=session_id,
        trace_context=trace_context,
        system_prompt=system_prompt,
        message=request.message,
    )
    public_base_url = build_public_base_url(http_request)
    cancel_event = Event()

    async def cancel_on_disconnect() -> None:
        try:
            while not cancel_event.is_set():
                if await http_request.is_disconnected():
                    cancel_event.set()
                    return
                await asyncio.sleep(0.1)
        except asyncio.CancelledError:
            return

    async def event_generator() -> AsyncGenerator[str, None]:
        watcher = asyncio.create_task(cancel_on_disconnect())
        queue: asyncio.Queue[str | Exception | None] = asyncio.Queue()

        async def produce_chunks() -> None:
            try:
                async for chunk in stream_dashboard_chat(
                    client,
                    model,
                    system_prompt,
                    messages,
                    db,
                    current_user,
                    provider,
                    public_base_url,
                    trace_context,
                    cancel_event,
                    attachments,
                    credential,
                    work=work,
                ):
                    if cancel_event.is_set():
                        break
                    await queue.put(chunk)
            except Exception as exc:
                await queue.put(exc)
            finally:
                await queue.put(None)

        producer = asyncio.create_task(produce_chunks())
        completed_normally = False
        try:
            while True:
                try:
                    item = await asyncio.wait_for(
                        queue.get(), timeout=DASHBOARD_CHAT_SSE_KEEPALIVE_SECONDS
                    )
                except TimeoutError:
                    if cancel_event.is_set():
                        break
                    yield ": ping\n\n"
                    continue

                if item is None:
                    completed_normally = True
                    break
                if isinstance(item, Exception):
                    raise item
                if cancel_event.is_set():
                    break
                yield item
        finally:
            if not completed_normally:
                cancel_event.set()
            producer.cancel()
            watcher.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await producer
            with contextlib.suppress(asyncio.CancelledError):
                await watcher

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


FIX_TRANSCRIPTION_PROMPT = """You are a text correction assistant. Your task is to fix speech-to-text transcription errors.

Rules:
1. Fix spelling mistakes and typos
2. Fix grammar and punctuation errors
3. Preserve the original meaning and intent
4. Keep the same language as the input
5. Do not add or remove information
6. Return ONLY the corrected text, nothing else

Common words (keywords when fixing transcription): Workflow , input , output, ai , agents , assistant.

Input text to fix:"""


@router.post("/fix-transcription", response_model=FixTranscriptionResponse)
async def fix_transcription(
    request: FixTranscriptionRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FixTranscriptionResponse:
    credential = await get_credential_for_user(request.credential_id, current_user, db)

    if not credential:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Credential not found",
        )

    if credential.type not in LLM_CREDENTIAL_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential must be an LLM type (OpenAI, Google, or Custom)",
        )

    config = decrypt_config(credential.encrypted_config)
    system_prompt = f"{FIX_TRANSCRIPTION_PROMPT} /nothink"
    client, _provider, model, _trace = resolve_model_binding(
        credential,
        config,
        request.model,
        system_prompt=system_prompt,
        message=request.text,
    )

    is_reasoning = is_reasoning_model(model)

    kwargs = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": request.text},
        ],
        "extra_body": {"disable_reasoning": True},
    }

    if not is_reasoning:
        kwargs["temperature"] = 0.3

    caller = completion_caller(client, model)
    try:
        response = caller(**kwargs)
    except Exception as exc:
        if rejects_disable_reasoning(exc, kwargs.get("extra_body")):
            kwargs.pop("extra_body", None)
            logger.info(
                "Retrying fix_transcription without extra_body (disable_reasoning not supported by model %s)",
                model,
            )
            response = caller(**kwargs)
        else:
            raise

    fixed_text = response.choices[0].message.content or request.text

    return FixTranscriptionResponse(fixed_text=fixed_text.strip())
