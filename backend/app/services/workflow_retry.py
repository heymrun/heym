"""Retry parameter resolution and lower-bound enforcement for workflow execution."""

from __future__ import annotations

from typing import Any


def resolve_node_retry_parameters(node_data: dict[str, Any]) -> tuple[int, int | float]:
    """Return floored (retry_max_attempts >= 1, retry_wait_seconds >= 0) for node execution."""
    if not node_data.get("retryEnabled", False):
        return 1, 0

    raw_attempts = node_data.get("retryMaxAttempts")
    try:
        parsed_attempts = int(float(raw_attempts)) if raw_attempts is not None else 3
    except (ValueError, TypeError):
        parsed_attempts = 3
    retry_max_attempts = max(1, parsed_attempts)

    raw_wait = node_data.get("retryWaitSeconds")
    try:
        parsed_wait = float(raw_wait) if raw_wait is not None else 5
        if isinstance(raw_wait, int):
            parsed_wait = int(raw_wait)
        elif isinstance(parsed_wait, float) and parsed_wait.is_integer():
            parsed_wait = int(parsed_wait)
    except (ValueError, TypeError):
        parsed_wait = 5
    retry_wait_seconds = max(0, parsed_wait)

    return retry_max_attempts, retry_wait_seconds
