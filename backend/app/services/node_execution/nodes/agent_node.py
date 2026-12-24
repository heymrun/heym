from __future__ import annotations

import copy
import time
from importlib import import_module

from app.services.agent_tool_observability import outline_tool_calls
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.review_people import (
    decider_metadata,
    named_people,
)


def _collect_generated_files_from_output(output: object) -> list[dict]:
    """Aggregate skill-generated file links found anywhere in an agent result.

    Skill tool results embed a ``_generated_files`` array under their tool call.
    Surfacing the union at the top level lets the execution log render a download
    button and lets expressions reference ``$agentLabel._generated_files`` even
    when JSON output mode replaces the raw agent result.
    """
    collected: list[dict] = []
    seen: set[str] = set()

    def _walk(value: object, depth: int) -> None:
        if depth > 6:
            return
        if isinstance(value, list):
            for item in value:
                _walk(item, depth + 1)
            return
        if not isinstance(value, dict):
            return
        files = value.get("_generated_files")
        if isinstance(files, list):
            for entry in files:
                if not isinstance(entry, dict):
                    continue
                key = str(entry.get("download_url") or entry.get("id") or "")
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                collected.append(copy.deepcopy(entry))
        for nested in value.values():
            _walk(nested, depth + 1)

    _walk(output, 0)
    return collected


def execute(ctx: NodeExecutionContext) -> object:
    """Execute the agent node."""
    _workflow_executor = import_module("app.services.workflow_executor")
    NodeResult = _workflow_executor.NodeResult  # noqa: N806
    NodeTraceableExecutionError = _workflow_executor.NodeTraceableExecutionError  # noqa: N806
    self = ctx.executor
    node_id = ctx.node_id
    inputs = ctx.inputs
    start_time = ctx.start_time
    node_type = ctx.node_type
    node_data = ctx.node_data
    node_label = ctx.node_label

    agent_guardrails_enabled = bool(node_data.get("guardrailsEnabled", False))
    agent_guardrails_config = (
        {
            "enabled": True,
            "categories": node_data.get("guardrailsCategories") or [],
            "severity": node_data.get("guardrailsSeverity", "medium"),
            "credential_id": node_data.get("guardrailCredentialId") or "",
            "model": node_data.get("guardrailModel") or "",
        }
        if agent_guardrails_enabled
        else None
    )
    agent_json_output_enabled = bool(node_data.get("jsonOutputEnabled", False))
    hitl_enabled = bool(node_data.get("hitlEnabled", False))
    if hitl_enabled and agent_json_output_enabled:
        raise ValueError("HITL is not supported when JSON output is enabled on the agent node.")
    # Looked up before the agent acts, so a wrong address does not surface after a tool has run.
    # A resumed run needs the people only if it asks again.
    is_resuming = node_id in self.hitl_resume_context
    deciders = named_people(ctx, "hitlDeciders") if hitl_enabled and not is_resuming else []
    output = self._execute_agent_node(
        node_id, inputs, node_data, guardrails_config=agent_guardrails_config
    )
    generated_files = _collect_generated_files_from_output(output)
    if generated_files:
        output["_generated_files"] = generated_files
    trace_id = self._pop_internal_trace_id(output)
    pending_meta = output.pop("_hitl_pending", None)
    agent_tool_calls = output.get("tool_calls")
    if agent_json_output_enabled and not output.get("error"):
        agent_output = output
        try:
            parsed = self._parse_json_output(str(output.get("text", "")))
            if isinstance(parsed, dict):
                output = dict(parsed)
            else:
                output = {"value": parsed}
        except Exception as exc:
            if trace_id:
                raise NodeTraceableExecutionError(
                    f"Agent JSON parse error: {exc}", trace_id
                ) from exc
            raise ValueError(f"Agent JSON parse error: {exc}") from exc
        if agent_output.get("fallbackUsed") is not None:
            output["fallbackUsed"] = agent_output["fallbackUsed"]
        if agent_output.get("model"):
            output["model"] = agent_output["model"]
        if isinstance(agent_output.get("usage"), dict):
            output["_usage"] = agent_output["usage"]
        if agent_output.get("json_repairs"):
            output["_json_repairs"] = agent_output["json_repairs"]
        if generated_files:
            output["_generated_files"] = generated_files
        self._restore_internal_trace_id(output, trace_id)
    if output.get("error"):
        if trace_id:
            raise NodeTraceableExecutionError(f"Agent error: {output.get('error')}", trace_id)
        raise ValueError(f"Agent error: {output.get('error')}")
    if hitl_enabled and isinstance(pending_meta, dict):
        if is_resuming:
            deciders = named_people(ctx, "hitlDeciders")
        summary = str(pending_meta.get("summary") or "").strip()
        if not summary:
            summary = f"{node_label} requires review."
        draft_text = str(pending_meta.get("draft_text") or output.get("text", "") or "")
        pending_output = {
            "decision": None,
            "summary": summary,
            "draftText": draft_text,
            "reviewUrl": None,
            "requestId": None,
            "expiresAt": None,
            "shareText": None,
            "shareMarkdown": None,
        }
        hitl_history = copy.deepcopy(output.get("hitlHistory") or [])
        if isinstance(hitl_history, list) and hitl_history:
            pending_output["hitlHistory"] = hitl_history
        execution_time_ms = (time.time() - start_time) * 1000
        pending_result = NodeResult(
            node_id=node_id,
            node_label=node_label,
            node_type=node_type,
            status="pending",
            output=pending_output,
            execution_time_ms=execution_time_ms,
            metadata={
                "hitl": {
                    "summary": summary,
                    "draft_text": draft_text,
                    "original_agent_output": copy.deepcopy(output),
                    "resume_mode": str(pending_meta.get("resume_mode") or "inject_output"),
                    "review_mode": str(pending_meta.get("review_mode") or "tool_call"),
                    "blocked_action": str(pending_meta.get("blocked_action") or "").strip() or None,
                    "tool_name": str(pending_meta.get("tool_name") or "").strip() or None,
                    "tool_source": str(pending_meta.get("tool_source") or "").strip() or None,
                    **decider_metadata(deciders),
                }
            },
        )
        if trace_id:
            pending_result.metadata["trace_id"] = trace_id
        if isinstance(hitl_history, list) and hitl_history:
            pending_result.metadata["hitl"]["history"] = hitl_history
        agent_state = pending_meta.get("agent_state")
        if isinstance(agent_state, dict) and agent_state:
            pending_result.metadata["hitl"]["agent_state"] = copy.deepcopy(agent_state)
        tool_arguments = pending_meta.get("tool_arguments")
        if isinstance(tool_arguments, dict):
            pending_result.metadata["hitl"]["approved_tool_call"] = {
                "tool_name": str(pending_meta.get("tool_name") or "").strip() or None,
                "tool_source": str(pending_meta.get("tool_source") or "").strip() or None,
                "tool_arguments": copy.deepcopy(tool_arguments),
                "match_strategy": str(pending_meta.get("match_strategy") or "exact_args"),
            }
        return pending_result
    self._restore_internal_trace_id(output, trace_id)
    tool_outline = outline_tool_calls(agent_tool_calls)
    if tool_outline:
        output["_tool_calls"] = tool_outline
    return output
