"""The notify branch of a question, made ready to run again for the next one."""

from __future__ import annotations

import copy

_PROGRESS = ("pending_count", "completed_nodes", "skipped_nodes")
# What a snapshot carries for the resume and the branch's own run does not know.
_FOR_RESUME = (
    "credentials_owner_id",
    "actor_user_id",
    "trace_user_id",
    "trigger_source",
    "public_base_url",
    "hitl_resume_mode",
    "hitl_agent_state",
    "hitl_approved_tool_call",
    "analytics_bucket_time",
    "held_back",
    "review_rounds",
)
NOTIFY_HANDLE = "hitl"


def has_notify_branch(snapshot: dict) -> bool:
    """Whether anything is connected to announce the question this run waits with."""
    return any(
        edge.get("source") == snapshot.get("paused_node_id")
        and edge.get("sourceHandle") == NOTIFY_HANDLE
        for edge in snapshot.get("edges") or []
    )


def after_notify(snapshot: dict, updated: dict) -> dict:
    """The snapshot to resume from once the branch ran: its progress, and what the resume needs."""
    merged = copy.deepcopy(updated)
    for key in _FOR_RESUME:
        if key in snapshot:
            merged[key] = copy.deepcopy(snapshot[key])
        elif key == "analytics_bucket_time":
            merged.pop(key, None)
    merged.pop("analytics_bucket_start", None)
    return merged


def remember_before_notify(snapshot: dict, updated: dict) -> None:
    """Keep in the updated snapshot how far the run was before the branch ran."""
    updated["before_notify"] = {
        key: copy.deepcopy(snapshot[key]) for key in _PROGRESS if key in snapshot
    }


def before_notify(snapshot: dict) -> dict:
    """The snapshot of a waiting run as if nobody had been told about the question yet."""
    kept = snapshot.get("before_notify")
    if not isinstance(kept, dict):
        return snapshot
    ran = set(snapshot.get("completed_nodes") or []) - set(kept.get("completed_nodes") or [])
    # A loop inside the branch goes through its items again.
    loop_states = {
        node_id: state
        for node_id, state in (snapshot.get("loop_states") or {}).items()
        if node_id not in ran
    }
    return {**snapshot, **copy.deepcopy(kept), "loop_states": loop_states}
