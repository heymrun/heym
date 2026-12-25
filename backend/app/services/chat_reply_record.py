"""What a chat reply consists of, read from the events its turn streams.

The turn worker feeds every event in while the turn runs. After a restart the stored events are
fed in again, which brings back the steps the user already saw without a second copy of them.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

from app.services.chat_eval_mode import EVAL_SUITE_SAVED_EVENT
from app.services.chat_steps import COMPRESSION_STEP, RESTART_STEP

RECOVERED_EVENT = "recovered"
RESTART_LABEL = "Recovered after a restart, continuing from here"
INTERRUPTED_SUMMARY = "Interrupted by a restart"
_UNNAMED = {"workflow": "Workflow", "suite": "Eval suite"}


def event_payload(chunk: str) -> dict[str, Any]:
    """The JSON of one `data:` event; empty for a comment or a malformed one."""
    if not chunk.startswith("data: "):
        return {}
    try:
        payload = json.loads(chunk[6:].strip())
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def workflow_marker(workflow_id: str, workflow_name: str) -> str:
    safe_name = workflow_name.replace("--", "").strip()
    return f"\n<!-- heym-workflow-id:{workflow_id} heym-workflow-name:{safe_name} -->"


def eval_suite_marker(suite_id: str, suite_name: str) -> str:
    """Keeps the suite's id in the history, so a later turn can change or run it."""
    safe_name = suite_name.replace("--", "").strip()
    return f"\n<!-- heym-eval-suite-id:{suite_id} heym-eval-suite-name:{safe_name} -->"


class RoundNarration:
    """Text a model round wrote before its tool calls, kept with the round's first call."""

    def __init__(self) -> None:
        self._round: object = None
        self._parts: list[str] = []

    def add(self, payload: dict) -> None:
        if payload.get("round") != self._round:
            self._round, self._parts = payload.get("round"), []
        self._parts.append(str(payload.get("text") or ""))

    def take(self) -> str:
        text = "".join(self._parts).split("```heym-clarify")[0].strip()
        self._parts = []
        return text


def ingest_tool_event(tool_calls: list[dict], payload: dict, narration: str = "") -> None:
    """Update the reply's steps in place from one stream event."""
    ptype = payload.get("type")
    if ptype == "tool_start":
        entry = {
            "id": str(payload.get("id") or ""),
            "name": str(payload.get("name") or ""),
            "label": str(payload.get("label") or ""),
            "args": payload.get("args") or {},
            "status": "running",
        }
        if narration:
            entry["narration"] = narration
        tool_calls.append(entry)
    elif ptype == "tool_end":
        tc_id = str(payload.get("id") or "")
        for entry in tool_calls:
            if entry.get("id") == tc_id:
                entry["response_summary"] = str(payload.get("response_summary") or "")
                entry["elapsed_ms"] = payload.get("elapsed_ms")
                entry["status"] = str(payload.get("status") or "success")
                break
    elif ptype == "compressed":
        tokens_before = int(payload.get("tokens_before") or 0)
        tokens_after = int(payload.get("tokens_after") or 0)
        tool_calls.append(
            {
                "id": f"cmp_{len(tool_calls)}",
                "name": COMPRESSION_STEP,
                "label": "Context compressed",
                "args": {"messages_compressed": int(payload.get("messages_compressed") or 0)},
                "response_summary": (
                    f"~{tokens_before // 1000}k → ~{tokens_after // 1000}k tokens"
                ),
                "elapsed_ms": payload.get("elapsed_ms"),
                "status": "compressed",
            }
        )
    elif ptype == RECOVERED_EVENT:
        stop_running_steps(tool_calls, INTERRUPTED_SUMMARY)
        if tool_calls and tool_calls[-1]["name"] == RESTART_STEP:
            return
        # The clients draw this step as a line across the reply.
        tool_calls.append(
            {
                "id": f"rst_{len(tool_calls)}",
                "name": RESTART_STEP,
                "label": RESTART_LABEL,
                "args": {},
                "status": "success",
            }
        )


def stop_running_steps(tool_calls: list[dict], summary: str) -> None:
    """Close the steps that never got their result."""
    for entry in tool_calls:
        if entry.get("status") == "running":
            entry["status"] = "cancelled"
            if not entry.get("response_summary"):
                entry["response_summary"] = summary


class ReplyRecord:
    """The reply a turn is writing: its text, its steps, and the ids of what it saved."""

    def __init__(self) -> None:
        self.tool_calls: list[dict] = []
        self.workflow_ids: list[str] = []
        self.eval_suite_ids: list[str] = []
        self._text: list[str] = []
        self._markers: list[str] = []
        self._narration = RoundNarration()

    @classmethod
    def replay(cls, chunks: Iterable[str], message_id: str) -> ReplyRecord:
        """The record as it was, from the stored events of the turn that writes `message_id`."""
        record = cls()
        for chunk in chunks:
            payload = event_payload(chunk)
            if payload.get("message_id") == message_id:
                record.add(payload)
        return record

    def add(self, payload: dict[str, Any]) -> None:
        ptype = payload.get("type")
        if ptype == "content":
            self._text.append(str(payload.get("text") or ""))
        elif ptype == "draft":
            self._narration.add(payload)
        elif ptype == "workflow_created":
            self._note(self.workflow_ids, payload, "workflow", workflow_marker)
        elif ptype == EVAL_SUITE_SAVED_EVENT:
            self._note(self.eval_suite_ids, payload, "suite", eval_suite_marker)
        elif ptype == RECOVERED_EVENT:
            # The model writes its answer again, so what it had written of it goes.
            self._text.clear()
            self._narration.take()
            ingest_tool_event(self.tool_calls, payload)
        elif ptype in ("tool_start", "tool_end", "compressed"):
            lead = self._narration.take() if ptype == "tool_start" else ""
            ingest_tool_event(self.tool_calls, payload, lead)

    def _note(
        self, ids: list[str], payload: dict, kind: str, marker: Callable[[str, str], str]
    ) -> None:
        item_id = str(payload.get(f"{kind}_id") or "").strip()
        if not item_id or item_id in ids:
            return
        name = str(payload.get(f"{kind}_name") or "").strip()
        ids.append(item_id)
        self._markers.append(marker(item_id, name or _UNNAMED[kind]))

    @property
    def content(self) -> str:
        """The text with the hidden markers of what the turn saved."""
        text = "".join(self._text)
        for marker in self._markers:
            if marker not in text:
                text += marker
        return text

    @property
    def is_empty(self) -> bool:
        return not self.content and not self.tool_calls
