"""Read-only history preview and trace mapping for Prompt Suite test case imports."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ExecutionHistory, LLMTrace, Workflow
from app.services.agent_suite_metrics import AUXILIARY_REQUEST_TYPES
from app.services.eval_common import EvalNotFoundError
from app.services.run_history_encryption import not_encrypted
from app.services.workflow_access import get_accessible_workflow, workflow_access_clause

ELIGIBLE_NODE_TYPES = frozenset({"llm", "agent"})
DEFAULT_HISTORY_PREVIEW_LIMIT = 20
MAX_HISTORY_PREVIEW_LIMIT = 50
_INTERNAL_TOOL_NAMES = frozenset({"_context_compression"})


@dataclass(frozen=True)
class HistoryCasePreview:
    """Mapped text preview for a single recorded LLM or Agent trace."""

    input: str
    expected_output: str
    used_tools: bool


@dataclass(frozen=True)
class HistorySourceNode:
    """An accessible workflow's LLM or Agent node selectable for import."""

    workflow_id: uuid.UUID
    workflow_name: str
    node_id: str
    node_label: str
    node_type: str


@dataclass(frozen=True)
class HistoryCasePreviewItem:
    """One eligible historical execution trace ready for user review and import."""

    execution_id: uuid.UUID
    trace_id: uuid.UUID
    started_at: datetime
    node_id: str
    node_type: str
    model: str | None
    input: str
    expected_output: str
    used_tools: bool


@dataclass(frozen=True)
class HistoryPreviewPage:
    """Bounded page of history previews plus how many entries were skipped."""

    items: list[HistoryCasePreviewItem]
    skipped_count: int
    has_more: bool
    limit: int
    offset: int


def _extract_strict_text(content: Any) -> str | None:
    """Extract plain text without converting unsupported multimodal blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    parts: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            return None
        if block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
        else:
            return None
    return "\n".join(parts) if parts else None


_HITL_TASK_PREFIX = "Continue the original task after human review.\n\nOriginal task:\n"
_HITL_TASK_MARKER = "\n\nHuman-approved Markdown plan:\n"
_HITL_HISTORY_NOTE = "This plan has been reviewed by a human. Continue from it and execute it now."


def _user_turn(previous: str | None, text: str | None) -> str | None:
    # Transports record repair_instruction and human-review resume prompts as user turns.
    # Match the generated templates without discarding ordinary chat history.
    if text:
        if (
            (
                text.startswith("Your previous reply could not be used: ")
                and "Reply again with only the corrected JSON object." in text
            )
            or text.startswith(
                "Human review decision received for a previous approval checkpoint.\nDecision: "
            )
            or text == _HITL_HISTORY_NOTE
        ):
            return previous
        if text.startswith(_HITL_TASK_PREFIX) and _HITL_TASK_MARKER in text:
            original = text[len(_HITL_TASK_PREFIX) :].split(_HITL_TASK_MARKER, 1)[0]
            return original or previous
    return text


def _extract_anthropic_user_and_tools(messages: list[Any]) -> tuple[str | None, bool]:
    used_tools = False
    last_user_text: str | None = None
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")
        if role == "tool" or msg.get("tool_calls"):
            used_tools = True
        if isinstance(content, list):
            has_tool_result = False
            has_unsupported = False
            texts: list[str] = []
            for block in content:
                if not isinstance(block, dict):
                    has_unsupported = True
                    continue
                btype = block.get("type")
                if btype == "tool_use":
                    used_tools = True
                elif btype == "tool_result":
                    used_tools = True
                    has_tool_result = True
                elif btype == "text" and isinstance(block.get("text"), str):
                    texts.append(block["text"])
                else:
                    has_unsupported = True
            if role == "user":
                if has_tool_result and not texts:
                    continue
                if has_unsupported:
                    last_user_text = None
                elif texts:
                    last_user_text = _user_turn(last_user_text, "\n".join(texts))
        elif role == "user":
            last_user_text = _user_turn(
                last_user_text, content if isinstance(content, str) else None
            )
    return last_user_text, used_tools


def _extract_gemini_user_and_tools(contents: list[Any]) -> tuple[str | None, bool]:
    used_tools = False
    last_user_text: str | None = None
    for item in contents:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        parts = item.get("parts")
        if not isinstance(parts, list):
            continue
        has_fn_response = False
        has_unsupported = False
        texts: list[str] = []
        for part in parts:
            if not isinstance(part, dict):
                has_unsupported = True
                continue
            if "functionCall" in part:
                used_tools = True
            elif "functionResponse" in part:
                used_tools = True
                has_fn_response = True
            elif isinstance(part.get("text"), str):
                if part.get("thought") is not True:
                    texts.append(part["text"])
            else:
                has_unsupported = True
        if role != "model":
            if has_fn_response and not texts:
                continue
            if has_unsupported:
                last_user_text = None
            elif texts:
                last_user_text = _user_turn(last_user_text, "\n".join(texts))
    return last_user_text, used_tools


def _extract_responses_user_and_tools(items: list[Any]) -> tuple[str | None, bool]:
    used_tools = False
    last_user_text: str | None = None
    for item in items:
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype in ("function_call", "function_call_output"):
            used_tools = True
            continue
        if item.get("role") == "user":
            last_user_text = _user_turn(last_user_text, _extract_strict_text(item.get("content")))
    return last_user_text, used_tools


def _extract_chat_user_and_tools(messages: list[Any]) -> tuple[str | None, bool]:
    used_tools = False
    last_user_text: str | None = None
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "tool" or msg.get("tool_calls"):
            used_tools = True
        if msg.get("role") == "user":
            last_user_text = _user_turn(last_user_text, _extract_strict_text(msg.get("content")))
    return last_user_text, used_tools


def _response_used_tools(response: dict[str, Any]) -> bool:
    metrics = response.get("tool_metrics")
    if isinstance(metrics, dict):
        count = metrics.get("count")
        if isinstance(count, int) and not isinstance(count, bool) and count > 0:
            return True
    tool_calls = response.get("tool_calls")
    if isinstance(tool_calls, list):
        for entry in tool_calls:
            if not isinstance(entry, dict):
                continue
            if entry.get("name") in _INTERNAL_TOOL_NAMES:
                continue
            return True
    return False


def trace_to_case(
    request: Any,
    response: Any,
    *,
    error: str | None = None,
    request_type: str | None = None,
) -> HistoryCasePreview | None:
    """Map recorded text only; callers must enforce run eligibility and access.

    Unsupported content is skipped rather than converted to an invented prompt.
    Preserves whitespace, newlines, and Unicode text verbatim.
    """
    if error or not isinstance(request, dict) or not isinstance(response, dict):
        return None
    if response.get("error") or response.get("cancelled"):
        return None

    output_raw = response.get("text")
    if not isinstance(output_raw, str):
        output_raw = response.get("content")
    if not isinstance(output_raw, str) or not output_raw.strip():
        return None

    if request_type == "messages":
        messages = request.get("messages")
        if not isinstance(messages, list):
            return None
        prompt, req_tools = _extract_anthropic_user_and_tools(messages)
    elif request_type == "generateContent":
        contents = request.get("contents")
        if not isinstance(contents, list):
            return None
        prompt, req_tools = _extract_gemini_user_and_tools(contents)
    elif request_type == "responses" or (
        not isinstance(request.get("messages"), list) and isinstance(request.get("input"), list)
    ):
        items = request.get("input")
        if not isinstance(items, list):
            return None
        prompt, req_tools = _extract_responses_user_and_tools(items)
    else:
        messages = request.get("messages")
        if not isinstance(messages, list):
            return None
        prompt, req_tools = _extract_chat_user_and_tools(messages)

    if not isinstance(prompt, str) or not prompt.strip():
        return None

    used_tools = req_tools or _response_used_tools(response)
    return HistoryCasePreview(input=prompt, expected_output=output_raw, used_tools=used_tools)


def _node_label(node: dict[str, Any], node_id: str) -> str:
    data = node.get("data") if isinstance(node.get("data"), dict) else {}
    label = data.get("label")
    return label.strip() if isinstance(label, str) and label.strip() else node_id


def _find_eligible_node(nodes: Any, node_id: str) -> dict[str, Any] | None:
    if not isinstance(nodes, list):
        return None
    for node in nodes:
        if (
            isinstance(node, dict)
            and node.get("id") == node_id
            and node.get("type") in ELIGIBLE_NODE_TYPES
        ):
            return node
    return None


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        return None


async def list_history_source_nodes(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    is_admin: bool | None = None,
) -> list[HistorySourceNode]:
    """List LLM and Agent nodes from workflows the caller is authorized to read."""
    rows = (
        await db.execute(
            select(Workflow.id, Workflow.name, Workflow.nodes).where(
                workflow_access_clause(user_id, is_admin=is_admin),
                Workflow.kind == "workflow",
            )
        )
    ).all()
    sources: list[HistorySourceNode] = []
    for wf_id, wf_name, nodes in rows:
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            node_type = node.get("type")
            node_id = node.get("id")
            if node_type not in ELIGIBLE_NODE_TYPES or not isinstance(node_id, str) or not node_id:
                continue
            sources.append(
                HistorySourceNode(
                    workflow_id=wf_id,
                    workflow_name=wf_name,
                    node_id=node_id,
                    node_label=_node_label(node, node_id),
                    node_type=node_type,
                )
            )
    sources.sort(key=lambda item: (item.workflow_name.lower(), item.node_label.lower()))
    return sources


async def preview_history_cases(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    workflow_id: uuid.UUID,
    node_id: str,
    limit: int = DEFAULT_HISTORY_PREVIEW_LIMIT,
    offset: int = 0,
    is_admin: bool | None = None,
) -> HistoryPreviewPage:
    """Return bounded, authorized, unencrypted history previews for one LLM or Agent node."""
    workflow = await get_accessible_workflow(db, workflow_id, user_id, is_admin=is_admin)
    if workflow is None:
        raise EvalNotFoundError("Workflow not found")

    node = _find_eligible_node(workflow.nodes, node_id)
    if node is None:
        raise EvalNotFoundError("LLM or Agent node not found")
    node_type = str(node["type"])

    bounded_limit = max(1, min(limit, MAX_HISTORY_PREVIEW_LIMIT))
    bounded_offset = max(0, offset)

    history_rows = (
        await db.execute(
            select(
                ExecutionHistory.id,
                ExecutionHistory.started_at,
                ExecutionHistory.node_results,
            )
            .where(
                ExecutionHistory.workflow_id == workflow_id,
                not_encrypted(),
                ExecutionHistory.status == "success",
            )
            .order_by(ExecutionHistory.started_at.desc(), ExecutionHistory.id.desc())
            .limit(bounded_limit + 1)
            .offset(bounded_offset)
        )
    ).all()

    has_more = len(history_rows) > bounded_limit
    page_rows = history_rows[:bounded_limit]

    candidates: list[tuple[uuid.UUID, datetime, uuid.UUID]] = []
    seen_trace_ids: set[uuid.UUID] = set()
    skipped_count = 0

    for execution_id, started_at, node_results in page_rows:
        if not isinstance(node_results, list):
            continue
        for entry in node_results:
            if not isinstance(entry, dict) or entry.get("node_id") != node_id:
                continue
            metadata = entry.get("metadata")
            output = entry.get("output")
            if (
                entry.get("status") == "skipped"
                or (isinstance(metadata, dict) and metadata.get("hitl_wait") is True)
                or (isinstance(metadata, dict) and metadata.get("hitl_phase") == "pre_review")
                or (isinstance(output, dict) and output.get("hitlPhase") == "pre_review")
            ):
                continue
            if entry.get("status") != "success":
                skipped_count += 1
                continue
            raw_trace_id = metadata.get("trace_id") if isinstance(metadata, dict) else None
            trace_uuid = _parse_uuid(raw_trace_id)
            if trace_uuid is None:
                skipped_count += 1
                continue
            if trace_uuid in seen_trace_ids:
                continue
            seen_trace_ids.add(trace_uuid)
            candidates.append((execution_id, started_at, trace_uuid))

    if not candidates:
        return HistoryPreviewPage(
            items=[],
            skipped_count=skipped_count,
            has_more=has_more,
            limit=bounded_limit,
            offset=bounded_offset,
        )

    trace_ids = [trace_uuid for _, _, trace_uuid in candidates]
    trace_rows = (
        await db.execute(
            select(
                LLMTrace.id,
                LLMTrace.request_type,
                LLMTrace.model,
                LLMTrace.request,
                LLMTrace.response,
                LLMTrace.error,
            ).where(
                LLMTrace.id.in_(trace_ids),
                LLMTrace.user_id == user_id,
                LLMTrace.workflow_id == workflow_id,
                LLMTrace.node_id == node_id,
                LLMTrace.request_type.not_in(AUXILIARY_REQUEST_TYPES),
            )
        )
    ).all()
    trace_by_id = {row.id: row for row in trace_rows}

    items: list[HistoryCasePreviewItem] = []
    for execution_id, started_at, trace_uuid in candidates:
        trace = trace_by_id.get(trace_uuid)
        if trace is None:
            skipped_count += 1
            continue
        mapped = trace_to_case(
            trace.request,
            trace.response,
            error=trace.error,
            request_type=trace.request_type,
        )
        if mapped is None:
            skipped_count += 1
            continue
        items.append(
            HistoryCasePreviewItem(
                execution_id=execution_id,
                trace_id=trace_uuid,
                started_at=started_at,
                node_id=node_id,
                node_type=node_type,
                model=trace.model,
                input=mapped.input,
                expected_output=mapped.expected_output,
                used_tools=mapped.used_tools,
            )
        )

    return HistoryPreviewPage(
        items=items,
        skipped_count=skipped_count,
        has_more=has_more,
        limit=bounded_limit,
        offset=bounded_offset,
    )
