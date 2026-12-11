from __future__ import annotations

from app.services.node_execution.base import NodeExecutionContext


def _unwrap_event(event: object) -> object:
    """Promote Events API inner event fields while keeping envelope and event.event.* paths."""
    if (
        isinstance(event, dict)
        and event.get("type") == "event_callback"
        and isinstance(event.get("event"), dict)
    ):
        return {**event, **event["event"]}
    return event


def execute(ctx: NodeExecutionContext) -> object:
    """Execute the slackTrigger node."""
    node_data = ctx.node_data

    trigger_inputs = node_data.get("_initial_inputs", {})
    output = {
        "event": _unwrap_event(trigger_inputs.get("event", {})),
        "headers": trigger_inputs.get("headers", {}),
    }
    return output
