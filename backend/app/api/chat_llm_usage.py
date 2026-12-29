"""LLM usage in chat: the calls, tokens and USD spend the Traces page shows, read-only.

Chat, Heym Work's Chat, MCP ``heym_chat`` and A2A share this tool. It reads the same function
as the Traces page (``load_trace_window``) with the same time ranges and filters, so both give
the same numbers. A filter value it cannot use is an error: ignoring it would answer with the
numbers of everything.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.traces import TraceWindow, load_trace_window
from app.db.models import Credential, CredentialType, User
from app.services.credential_access import accessible_credential_clause
from app.services.trace_metrics import RANGE_TABLE, TraceSourceRow, compute_trace_sources

TOOL_NAME = "get_llm_usage"
TOOL_LABEL = "Reading LLM usage..."
TIME_RANGES = (*RANGE_TABLE, "all")
DEFAULT_TIME_RANGE = "7d"
# The latest buckets an answer carries; only "all" can have more.
MAX_TIME_BUCKETS = 31
MAX_CREDENTIAL_NAMES = 50

# The Source filter of the Traces page (`sourceOptions` in TracesPanel.vue).
TRACE_SOURCES: dict[str, str] = {
    "workflow": "LLM and Agent nodes of workflow runs",
    "assistant": "the canvas AI Assistant",
    "ai_ask": "Ask AI in the execution log",
    "ai_builder": "the workflow AI Builder",
    "workflow_analyze": "Workflow Analysis",
    "expression_builder": "Build with AI in the expression dialog",
    "dashboard_chat": "Chat, also when it is used from Slack, MCP or a Heym node",
    "skill_builder": "the Skill Builder",
    "data_table_ai": "creating and fine-tuning data tables",
    "decision_ai": "decision questions",
    "dashboard_widget_ai": "creating and fine-tuning dashboard widgets",
    "alert_builder": "the Alert Builder",
    "evals": "Evals",
}
# The Credential filter of the Traces page (`GET /credentials/llm`).
_CREDENTIAL_TYPES = (
    CredentialType.openai,
    CredentialType.google,
    CredentialType.custom,
    CredentialType.model_router,
)

LLM_USAGE_TOOL_SCHEMA: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Get what the user's LLM calls used and cost, with the numbers of the Traces page: "
            "calls, tokens, USD cost, average latency and error rate, by model, by source and "
            "over time. Covers every LLM call of the user: workflow runs, Chat, the AI "
            "Assistant, Evals and the rest. Use for any question about spend, cost, USD, tokens "
            "or LLM calls (e.g. 'how much did we spend today?', 'bugün kaç usd token "
            "harcadık?', 'which model costs the most?', 'what did Chat cost this week?'). Pick "
            "time_range and the filters from the question. The reply being written now is not "
            "counted yet. Read-only."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "time_range": {
                    "type": "string",
                    "enum": list(TIME_RANGES),
                    "description": (
                        "Window up to now: 1h, 3h or 6h, 24h (also for 'today'), 7d (also when "
                        "the question names no period), 30d, or all."
                    ),
                },
                "source": {
                    "type": "string",
                    "enum": list(TRACE_SOURCES),
                    "description": "Optional. Only calls made by: "
                    + "; ".join(f"{name} = {what}" for name, what in TRACE_SOURCES.items())
                    + ". Omit for everything.",
                },
                "credential": {
                    "type": "string",
                    "description": "Optional. Name or id of the LLM credential that was used.",
                },
                "workflow_id": {
                    "type": "string",
                    "description": (
                        "Optional. UUID of one workflow (from list_workflows). Without source it "
                        "counts the workflow's own runs, like the page."
                    ),
                },
                "model": {
                    "type": "string",
                    "description": "Optional. Exact model name, as listed in by_model.",
                },
                "search": {
                    "type": "string",
                    "description": (
                        "Optional. Text to find in the model, node, workflow and credential "
                        "names and in the request and response."
                    ),
                },
            },
            "required": ["time_range"],
        },
    },
}


def _text(args: dict[str, Any], key: str) -> str | None:
    value = args.get(key)
    return (str(value).strip() or None) if value is not None else None


async def _find_credential(
    db: AsyncSession, user_id: uuid.UUID, wanted: str
) -> tuple[uuid.UUID, str] | str:
    """The credential's id and name, or the reason why none was picked."""
    rows = (
        await db.execute(
            select(Credential.id, Credential.name)
            .where(accessible_credential_clause(user_id), Credential.type.in_(_CREDENTIAL_TYPES))
            .order_by(Credential.name, Credential.id)
        )
    ).all()
    found = (
        [row for row in rows if str(row.id) == wanted.lower()]
        or [row for row in rows if row.name == wanted]
        or [row for row in rows if row.name.casefold() == wanted.casefold()]
    )
    if len(found) == 1:
        return found[0].id, found[0].name
    if found:
        ids = ", ".join(str(row.id) for row in found)
        return f'Several LLM credentials are called "{wanted}". Pass one of these ids: {ids}'
    names = ", ".join(row.name for row in rows[:MAX_CREDENTIAL_NAMES])
    return f'No LLM credential "{wanted}". The user has: {names or "none"}'


def _payload(
    time_range: str, filters: dict[str, str], window: TraceWindow, sources: list[TraceSourceRow]
) -> dict[str, Any]:
    kpis = window.stats.kpis
    buckets = window.stats.by_time[-MAX_TIME_BUCKETS:]
    left_out = len(window.stats.by_time) - len(buckets)
    payload: dict[str, Any] = {
        "time_range": time_range,
        "window_start": window.start.isoformat() if window.start else None,
        "window_end": window.end.isoformat(),
        "filters": filters,
        "total_calls": kpis.total_calls,
        "error_calls": kpis.error_calls,
        "cancelled_calls": kpis.total_calls - kpis.success_calls - kpis.error_calls,
        "error_pct": kpis.error_pct,
        "prompt_tokens": kpis.prompt_tokens,
        "completion_tokens": kpis.completion_tokens,
        "total_tokens": kpis.total_tokens,
        "total_cost_usd": round(float(kpis.total_cost_usd), 6),
        "avg_latency_ms": round(kpis.avg_latency_ms, 1),
        # Their calls and tokens count, their cost is unknown and not in total_cost_usd.
        "unpriced_models": kpis.unpriced_models,
        "by_model": [
            {
                "model": row.model,
                "provider": row.provider,
                "calls": row.calls,
                "total_tokens": row.total_tokens,
                "cost_usd": round(float(row.cost_usd), 6),
                "output_tokens_per_second": row.output_tokens_per_second,
            }
            for row in window.stats.by_model
        ],
        "by_source": [
            {
                "source": row.source,
                "calls": row.calls,
                "total_tokens": row.total_tokens,
                "cost_usd": round(float(row.cost_usd), 6),
            }
            for row in sources
        ],
        "bucket_minutes": window.bucket_seconds // 60,
        "by_time": [
            {
                "bucket_start": row.bucket_start.isoformat(),
                "calls": row.calls,
                "errors": row.error,
                "total_tokens": row.total_tokens,
                "cost_usd": round(float(row.cost_usd), 6),
            }
            for row in buckets
        ],
    }
    if left_out:
        payload["by_time_older_buckets_left_out"] = left_out
    if filters and kpis.total_calls == 0:
        payload["note"] = (
            "No LLM call matches these filters in this window. A model name must match exactly; "
            "call again without the filter to see which models and sources there are."
        )
    return payload


async def call_llm_usage_tool(
    db: AsyncSession, user: User, arguments: dict[str, Any]
) -> dict[str, Any]:
    """The user's own LLM usage for the window and filters the model picked."""
    time_range = _text(arguments, "time_range") or DEFAULT_TIME_RANGE
    if time_range not in TIME_RANGES:
        return {"error": f"Unknown time_range. Use one of: {', '.join(TIME_RANGES)}"}
    source = _text(arguments, "source")
    if source is not None and source not in TRACE_SOURCES:
        return {"error": f"Unknown source. Use one of: {', '.join(TRACE_SOURCES)}"}

    workflow_id: uuid.UUID | None = None
    if (workflow_text := _text(arguments, "workflow_id")) is not None:
        try:
            workflow_id = uuid.UUID(workflow_text)
        except ValueError:
            return {"error": "workflow_id must be a workflow's UUID from list_workflows"}
        # The page offers the workflow filter under this source only.
        source = source or "workflow"

    credential_id: uuid.UUID | None = None
    credential_name: str | None = None
    if (wanted := _text(arguments, "credential")) is not None:
        found = await _find_credential(db, user.id, wanted)
        if isinstance(found, str):
            return {"error": found}
        credential_id, credential_name = found

    model = _text(arguments, "model")
    search = _text(arguments, "search")
    window = await load_trace_window(
        db,
        user.id,
        range_key=time_range,
        source=source,
        credential_id=credential_id,
        workflow_id=workflow_id,
        search=search,
        model=model,
    )
    sources = await compute_trace_sources(
        db, user_id=user.id, filters=window.filters, search=search
    )
    chosen = {
        "source": source,
        "credential": credential_name,
        "workflow_id": str(workflow_id) if workflow_id else None,
        "model": model,
        "search": search,
    }
    return _payload(time_range, {k: v for k, v in chosen.items() if v}, window, sources)


def summarize_llm_usage(result: dict[str, Any]) -> str:
    """The headline numbers for the step in the conversation."""
    if result.get("error"):
        return f"Error: {str(result['error'])[:150]}"
    cost = float(result.get("total_cost_usd") or 0)
    # Cents hide a small spend: $0.0004 is not $0.00.
    shown = f"${cost:,.2f}" if cost >= 0.01 or cost == 0 else f"${cost:.4f}"
    return (
        f"LLM usage ({result.get('time_range')}): {int(result.get('total_calls') or 0):,} call(s), "
        f"{int(result.get('total_tokens') or 0):,} tokens, {shown}"
    )
