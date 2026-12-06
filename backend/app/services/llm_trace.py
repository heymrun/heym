import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from app.db.models import LLMTrace
from app.db.session import SessionLocal
from app.services.agent_tool_observability import (
    get_agent_tool_payload_limits,
    sanitize_trace_tool_payloads,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LLMTraceContext:
    user_id: uuid.UUID
    credential_id: uuid.UUID
    workflow_id: uuid.UUID | None = None
    node_id: str | None = None
    node_label: str | None = None
    source: str = "workflow"
    # Provider request correlation, also stored on the trace; never a credential.
    session_id: str | None = None
    # Set when a Model Router chose the model. `credential_id` above stays the
    # credential that actually served the request.
    router_credential_id: uuid.UUID | None = None
    router_label: str | None = None
    # Merged into the recorded response so the routed request's own trace detail can
    # show routing in Duration Breakdown and Steps, not only as a separate row.
    model_routing: dict[str, Any] | None = None
    trace_ids: list[uuid.UUID] = field(default_factory=list, compare=False, repr=False)


def record_llm_trace(
    context: LLMTraceContext,
    request_type: str,
    request: dict[str, Any] | None,
    response: dict[str, Any] | None,
    model: str | None = None,
    provider: str | None = None,
    error: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    total_tokens: int | None = None,
    elapsed_ms: float | None = None,
) -> uuid.UUID | None:
    """Persist a single LLM trace entry for later inspection."""
    try:
        if context.model_routing is not None:
            response = {**(response or {}), "model_routing": context.model_routing}
        max_chars, max_depth, max_total_chars = get_agent_tool_payload_limits()
        safe_request, safe_response = sanitize_trace_tool_payloads(
            request or {},
            response or {},
            max_chars=max_chars,
            max_depth=max_depth,
            max_total_chars=max_total_chars,
        )
        with SessionLocal() as db:
            trace = LLMTrace(
                user_id=context.user_id,
                credential_id=context.credential_id,
                router_credential_id=context.router_credential_id,
                router_label=context.router_label,
                workflow_id=context.workflow_id,
                source=context.source,
                session_id=(context.session_id or "")[:64] or None,
                request_type=request_type,
                provider=provider,
                model=model,
                node_id=context.node_id,
                node_label=context.node_label,
                request=safe_request,
                response=safe_response,
                error=error,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                elapsed_ms=elapsed_ms,
            )
            db.add(trace)
            db.commit()
            context.trace_ids.append(trace.id)
            return trace.id
    except Exception:
        logger.exception("Failed to sanitize or record LLM trace")
    return None
