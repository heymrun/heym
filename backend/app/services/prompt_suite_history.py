"""Map an authorized workflow trace to a plain prompt-suite case preview."""

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class HistoryCasePreview:
    input: str
    expected_output: str
    used_tools: bool


def trace_to_case(
    request: Any, response: Any, *, error: str | None = None
) -> HistoryCasePreview | None:
    """Map recorded text only; callers must enforce run eligibility and access.

    Unsupported content is skipped rather than converted to an invented prompt.
    """
    if error or not isinstance(request, dict) or not isinstance(response, dict):
        return None
    if response.get("error") or response.get("cancelled"):
        return None
    messages = request.get("messages")
    if not isinstance(messages, list):
        return None
    user = next(
        (m for m in reversed(messages) if isinstance(m, dict) and m.get("role") == "user"),
        None,
    )
    if user is None:
        return None
    prompt = user.get("content")
    output = response.get("text")
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    if not isinstance(output, str) or not output.strip():
        return None
    metrics = response.get("tool_metrics")
    count = metrics.get("count") if isinstance(metrics, dict) else None
    used_tools = (
        (isinstance(count, int) and count > 0)
        or bool(response.get("tool_calls"))
        or any(
            isinstance(m, dict) and (m.get("role") == "tool" or m.get("tool_calls"))
            for m in messages
        )
    )
    return HistoryCasePreview(prompt, output, used_tools)
