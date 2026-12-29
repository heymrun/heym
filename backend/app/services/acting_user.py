"""``$actor``: the signed-in person whose action started a run.

Set from the session by the route that starts the run, never from what the browser sends.
It travels in the run's inputs, so it reaches the cluster run queue and HITL resume snapshots.
"""

from collections.abc import Callable, Iterable
from typing import Any

ACTOR_INPUT_KEY = "__heym_actor"
ACTOR_CONTEXT_NAME = "actor"
NO_ACTOR: dict[str, str | None] = {"userEmail": None, "userName": None}


def actor_fields(user: Any) -> dict[str, str | None]:
    """What a workflow reads as ``$actor``; empty fields when nobody acted."""
    if user is None:
        return dict(NO_ACTOR)
    return {"userEmail": user.email, "userName": user.name}


def actor_inputs(user: Any) -> dict[str, Any]:
    """Run inputs for a run ``user`` started, or none when nobody did."""
    return {} if user is None else {ACTOR_INPUT_KEY: actor_fields(user)}


def actor_from_inputs(inputs: Any) -> dict[str, str | None] | None:
    """Who started the run these inputs belong to, or None."""
    actor = inputs.get(ACTOR_INPUT_KEY) if isinstance(inputs, dict) else None
    return {key: actor.get(key) for key in NO_ACTOR} if isinstance(actor, dict) else None


def without_actor(inputs: Any) -> Any:
    """The inputs a start node hands to the workflow, without the internal key."""
    if not isinstance(inputs, dict) or ACTOR_INPUT_KEY not in inputs:
        return inputs
    return {key: value for key, value in inputs.items() if key != ACTOR_INPUT_KEY}


def is_a_label(nodes: Iterable[dict[str, Any]]) -> bool:
    """Whether a node is labelled ``actor``; then ``$actor`` reads that node."""
    return any((node.get("data") or {}).get("label") == ACTOR_CONTEXT_NAME for node in nodes)


def put_in_context(
    context: dict[str, Any], actor: dict[str, str | None] | None, wrap: Callable[[Any], Any]
) -> None:
    """Add ``$actor``. Upstream data with an ``actor`` key must not pass for who acted."""
    if actor is not None or ACTOR_CONTEXT_NAME not in context:
        context[ACTOR_CONTEXT_NAME] = wrap(dict(actor or NO_ACTOR))
