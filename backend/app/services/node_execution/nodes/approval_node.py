"""The approval step: Heym asks a person and the flow waits for the answer.

The question waits in Heym, on every screen that shows requests, and with a channel filled in it
is also a message in Slack. The first answer counts, wherever it comes from.
"""

from __future__ import annotations

import copy
import time
from importlib import import_module

from app.db.session import SessionLocal
from app.services.approval_slack import ask_in_slack
from app.services.approval_step import (
    DEFAULT_CLOSE_HOURS,
    DEFAULT_REMIND_HOURS,
    MAX_CLOSE_HOURS,
    RECORD,
)
from app.services.file_sandbox.detect import file_id_candidates
from app.services.file_sandbox.manifest import accessible_files_by_id
from app.services.node_execution.base import NodeExecutionContext
from app.services.node_execution.review_pause import first_line, waiting_result
from app.services.node_execution.review_people import decider_metadata, named_people
from app.services.review_question import (
    KIND_APPROVAL,
    KIND_CHOICE,
    KIND_FORM,
    ReviewQuestion,
    read_fields,
    read_options,
)
from app.services.review_revision import reviser_of
from app.services.slack_service import (
    MAX_BUTTONS,
    MAX_FORM_FIELDS,
    normalize_buttons,
    normalize_form_fields,
)

_KINDS = (KIND_APPROVAL, KIND_CHOICE, KIND_FORM)
_MAX_FILES = 10


def _text(ctx: NodeExecutionContext, key: str) -> str:
    template = str(ctx.node_data.get(key) or "")
    return ctx.executor.evaluate_nonempty_message_template(
        template, ctx.inputs, ctx.node_id
    ).strip()


def _hours(ctx: NodeExecutionContext, key: str, default: int, *, name: str) -> float:
    raw = ctx.node_data.get(key)
    if raw is None or raw == "":
        return default
    try:
        hours = float(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number of hours.") from None
    if not 0 <= hours <= MAX_CLOSE_HOURS:
        raise ValueError(f"{name} must be between 0 and {MAX_CLOSE_HOURS} hours.")
    return hours


def _rows(ctx: NodeExecutionContext, key: str) -> list[dict]:
    """The filled rows of a list field; the editor keeps an empty one at the end."""
    raw = ctx.node_data.get(key)
    return [
        item
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, dict) and str(item.get("label") or "").strip()
    ]


def _options(ctx: NodeExecutionContext) -> list[dict]:
    rows = _rows(ctx, "approvalOptions")
    if not rows:
        raise ValueError("Add at least one answer people can choose.")
    if len(rows) > MAX_BUTTONS:
        raise ValueError(f"A question can offer at most {MAX_BUTTONS} answers.")
    options = normalize_buttons(rows)
    if len({option["value"] for option in options}) < len(options):
        raise ValueError("Two answers have the same value. Give each one its own.")
    return options


def _fields(ctx: NodeExecutionContext) -> list[dict]:
    rows = _rows(ctx, "approvalFields")
    if not rows:
        raise ValueError("Add at least one field to fill in.")
    if len(rows) > MAX_FORM_FIELDS:
        raise ValueError(f"A form can ask for at most {MAX_FORM_FIELDS} things.")
    fields = normalize_form_fields(rows)
    for field in fields:
        if field["type"] == "select" and not field["options"]:
            raise ValueError(f"Add the options people can pick for {field['label']}.")
    return fields


def _files(ctx: NodeExecutionContext) -> list[dict]:
    """The files the steps before this one gave it, the newest first."""
    actor_id = ctx.executor.actor_user_id
    candidates = file_id_candidates(ctx.inputs) if actor_id is not None else set()
    if not candidates:
        return []
    with SessionLocal() as db:
        files = accessible_files_by_id(db, actor_id, candidates, scope=ctx.executor.file_scope)
    return [
        {
            "id": str(file.id),
            "filename": file.name,
            "mime_type": file.mime,
            "size_bytes": file.size,
        }
        for file in files[:_MAX_FILES]
    ]


def _draft(ctx: NodeExecutionContext) -> str:
    draft = _text(ctx, "approvalDraft")
    if not draft and str(ctx.node_data.get("approvalDraft") or "").strip():
        # Asked without it, an approval would let the question itself go out as the text.
        raise ValueError("The text to approve came out empty, so there is nothing to ask about.")
    return draft


def execute(ctx: NodeExecutionContext) -> object:
    """Ask, and leave the run waiting. The answer comes back through the resume."""
    executor = ctx.executor
    if ctx.node_id in executor.skipped_nodes:
        # Another step switched this one off while it waited for its turn to ask.
        return import_module("app.services.workflow_executor").NodeResult(
            node_id=ctx.node_id,
            node_label=ctx.node_label,
            node_type=ctx.node_type,
            status="skipped",
            output={},
            execution_time_ms=(time.time() - ctx.start_time) * 1000,
        )
    if executor.cannot_ask:
        raise ValueError(executor.cannot_ask)

    kind = str(ctx.node_data.get("approvalKind") or KIND_APPROVAL)
    if kind not in _KINDS:
        raise ValueError(f"Unknown kind of question: {kind}")
    message = _text(ctx, "message")
    if not message:
        raise ValueError("What Heym asks is empty. Write the question.")
    draft = _draft(ctx) if kind == KIND_APPROVAL else ""
    close_hours = _hours(ctx, "approvalCloseHours", DEFAULT_CLOSE_HOURS, name="The end")
    if not close_hours:
        raise ValueError("The end must be at least one hour after the question.")
    remind_hours = _hours(ctx, "approvalRemindHours", DEFAULT_REMIND_HOURS, name="The reminder")

    options = _options(ctx) if kind == KIND_CHOICE else []
    fields = _fields(ctx) if kind == KIND_FORM else []
    reviser_id = None
    if kind == KIND_APPROVAL:
        reviser_id = reviser_of(
            executor,
            ctx.node_id,
            wanted=str(ctx.node_data.get("approvalRevisedBy") or "").strip(),
            templates=(ctx.node_data.get("approvalDraft"), ctx.node_data.get("message")),
        )
    people = named_people(ctx, "approvalDeciders")
    files = _files(ctx)

    posted: dict = {}
    kept: dict = {RECORD: {"revises": reviser_id}}
    earlier = copy.deepcopy(executor.review_rounds.get(ctx.node_id) or [])
    if earlier:
        kept["hitlHistory"] = earlier
    if files:
        kept["_generated_files"] = files
    channel_name = ""
    if str(ctx.node_data.get("slackChannel") or "").strip():
        # Last, so that nothing is posted for a question that cannot be asked.
        posted, kept["_slack"] = ask_in_slack(
            ctx,
            kind=kind,
            message=message,
            draft=draft,
            options=options,
            fields=fields,
            people=people,
            files=files,
            can_request_changes=reviser_id is not None,
        )
        channel_name = kept["_slack"]["channelName"]

    question = ReviewQuestion(
        kind=kind,
        message=message,
        options=read_options(options),
        fields=read_fields(fields),
        can_request_changes=reviser_id is not None,
        can_edit=kind == KIND_APPROVAL and bool(draft),
        slack_channel=channel_name,
    )
    return waiting_result(
        ctx,
        summary=first_line(message),
        draft_text=draft or message,
        review_mode="approval",
        posted=posted,
        kept=kept,
        question=question.stored(),
        history=earlier,
        close_hours=close_hours,
        remind_hours=remind_hours if remind_hours < close_hours else 0,
        **decider_metadata(people),
    )
