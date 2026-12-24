"""How a step stops the run and waits for a person."""

from __future__ import annotations

import time
from importlib import import_module

from app.services.node_execution.base import NodeExecutionContext

_SUMMARY_LIMIT = 280


def first_line(text: str) -> str:
    """The first line with words in it, as the title of a question."""
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line[:_SUMMARY_LIMIT]


def waiting_result(
    ctx: NodeExecutionContext,
    *,
    summary: str,
    draft_text: str,
    review_mode: str,
    posted: dict,
    kept: dict,
    **asks: object,
) -> object:
    """The pending result of a step that asked.

    ``posted`` is what the step already gives the flow, such as where its message is, and ``kept``
    comes back with the answer. ``asks`` says more about the question, as
    ``hitl_service.persist_pending_hitl_execution`` reads it.
    """
    node_result_class = import_module("app.services.workflow_executor").NodeResult
    return node_result_class(
        node_id=ctx.node_id,
        node_label=ctx.node_label,
        node_type=ctx.node_type,
        status="pending",
        output={
            "decision": None,
            "summary": summary,
            "draftText": draft_text,
            "reviewUrl": None,
            "requestId": None,
            "expiresAt": None,
            "shareText": None,
            "shareMarkdown": None,
            **posted,
        },
        execution_time_ms=(time.time() - ctx.start_time) * 1000,
        metadata={
            "hitl": {
                "summary": summary,
                "draft_text": draft_text,
                "original_agent_output": {**posted, **kept},
                "resume_mode": "inject_output",
                "review_mode": review_mode,
                **asks,
            }
        },
    )
