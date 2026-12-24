"""Answers to Slack approvals, buttons and forms.

A click or a submitted modal finds the review its key belongs to, records who answered
and how on the review itself, and resumes the run. A decision made in Heym instead
replaces the buttons in Slack with a note, so the message does not invite a second answer.
So does the end of a review nobody answered; asked again, it gets a new message.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Credential, CredentialType, HITLRequest
from app.db.session import async_session_maker
from app.services import slack_service as slack
from app.services.approval_step import is_approval_step
from app.services.encryption import decrypt_config
from app.services.review_decisions import (
    CHANGES,
    IN_SLACK,
    DecidedBy,
    DecidedIn,
    Decision,
    question_of,
    store_decision,
)

logger = logging.getLogger("slack_interactions")

_ANSWERS = ("choice", "values", "note")
_DECLINED = f":grey_question: \u201c{slack.DECLINE_LABEL}\u201d answered by"


@dataclass(frozen=True)
class SlackAnswer:
    """One person's answer, as a review decision plus what the step outputs."""

    decision: str
    answer: dict
    note: str
    edited_text: str | None = None
    refusal_reason: str | None = None


async def bot_credential(db: AsyncSession, credential_id: str) -> slack.SlackBotConfig | None:
    """The bot configuration of a `slack_bot` credential, or None."""
    try:
        cred_uuid = uuid.UUID(str(credential_id))
    except (ValueError, AttributeError):
        return None
    credential = (
        await db.execute(
            select(Credential).where(
                Credential.id == cred_uuid, Credential.type == CredentialType.slack_bot
            )
        )
    ).scalar_one_or_none()
    if credential is None:
        return None
    try:
        return slack.bot_config(decrypt_config(credential.encrypted_config))
    except slack.SlackApiError:
        return None


def internals(hitl_request: HITLRequest) -> dict:
    """What the Slack step stored about its message on the review."""
    stored = hitl_request.original_agent_output or {}
    value = stored.get("_slack") if isinstance(stored, dict) else None
    return value if isinstance(value, dict) else {}


async def find_waiting_request(
    db: AsyncSession, key: str, credential_id: str
) -> HITLRequest | None:
    """The review still waiting on this key, posted with this credential."""
    if not key:
        return None
    rows = (
        await db.execute(
            select(HITLRequest).where(
                HITLRequest.status == "pending",
                HITLRequest.expires_at > datetime.now(timezone.utc),
                HITLRequest.original_agent_output[("_slack", "key")].as_string() == key,
            )
        )
    ).scalars()
    for row in rows:
        if internals(row).get("credentialId") == str(credential_id):
            return row
    return None


def may_answer(hitl_request: HITLRequest, user_id: str) -> bool:
    """Whether this Slack user is allowed to answer.

    An empty list lets anyone answer, except on a request that names people: then none of them
    was found in Slack, and they answer in Heym.
    """
    allowed = internals(hitl_request).get("allowedUsers") or []
    return user_id in allowed if allowed else not hitl_request.deciders_only


def user_ref(user: object) -> dict:
    """The Slack user who answered, as the step outputs it."""
    data = user if isinstance(user, dict) else {}
    return {
        "id": str(data.get("id") or ""),
        "name": str(data.get("name") or data.get("username") or ""),
    }


def answer_for_action(hitl_request: HITLRequest, action_id: str, user: dict) -> SlackAnswer | None:
    """The answer a button gives on its own; None for buttons that open a modal."""
    who = f"<@{user['id']}>"
    if action_id == slack.ACTION_APPROVE:
        return SlackAnswer(
            "accept",
            {"approval": "approved", "user": user},
            f":white_check_mark: Approved by {who}",
        )
    if action_id == slack.ACTION_REJECT and internals(hitl_request).get("canDecline"):
        return SlackAnswer("refuse", {"user": user}, f"{_DECLINED} {who}")
    if action_id == slack.ACTION_REJECT:
        by_step = is_approval_step(hitl_request.original_agent_output)
        return SlackAnswer(
            "refuse",
            {"approval": "rejected", "user": user},
            f":no_entry: Rejected by {who}",
            # An approval step says who and where on its own; the reason is only what somebody wrote.
            refusal_reason=None
            if by_step
            else f"Rejected in Slack by {user['name'] or user['id']}",
        )
    if action_id.startswith(slack.ACTION_CHOICE_PREFIX):
        buttons = internals(hitl_request).get("buttons") or []
        try:
            button = buttons[int(action_id.removeprefix(slack.ACTION_CHOICE_PREFIX))]
        except (ValueError, IndexError):
            return None
        choice = {"label": button.get("label"), "value": button.get("value")}
        return SlackAnswer(
            "accept",
            {"choice": choice, "user": user},
            f":ballot_box_with_check: {who} chose *{choice['label']}*",
        )
    return None


def answer_for_view(hitl_request: HITLRequest, view: dict, user: dict) -> SlackAnswer | None:
    """The answer a submitted modal gives."""
    who = f"<@{user['id']}>"
    callback_id = view.get("callback_id")
    if callback_id == slack.VIEW_CHANGES:
        comment = str(
            slack.read_form_values(view.get("state") or {}, [{"name": "comment"}]).get("comment")
            or ""
        ).strip()
        if is_approval_step(hitl_request.original_agent_output):
            if not question_of(hitl_request).can_request_changes:
                return None
            wanted = comment or "Changes requested"
            return SlackAnswer(
                CHANGES,
                {"note": wanted, "user": user},
                f":pencil2: Changes requested by {who}: {slack.escape_text(wanted)}",
            )
        return SlackAnswer(
            "edit",
            {"approval": "changes_requested", "comment": comment, "user": user},
            f":pencil2: Changes requested by {who}: {comment}",
            edited_text=comment or "Changes requested",
        )
    if callback_id == slack.VIEW_FORM:
        fields = internals(hitl_request).get("fields") or []
        values = slack.read_form_values(view.get("state") or {}, fields)
        return SlackAnswer(
            "accept", {"values": values, "user": user}, f":memo: Form submitted by {who}"
        )
    return None


async def record_answer(db: AsyncSession, hitl_request: HITLRequest, answer: SlackAnswer) -> bool:
    """Resolve the review with this answer. False when someone else answered first."""
    merged = copy.deepcopy(hitl_request.original_agent_output or {})
    merged.setdefault("_slack", {})["answer"] = answer.answer
    person = answer.answer.get("user") or {}
    return await store_decision(
        db,
        hitl_request,
        Decision(
            answer.decision,
            edited_text=answer.edited_text,
            refusal_reason=answer.refusal_reason,
            answer={key: answer.answer[key] for key in _ANSWERS if key in answer.answer} or None,
            step_output=merged,
        ),
        by=DecidedBy(name=str(person.get("name") or person.get("id") or "")),
        place=DecidedIn(IN_SLACK, str(merged.get("channel") or "")),
    )


def replace_buttons(token: str, hitl_request: HITLRequest, note: str) -> None:
    """Swap the message's buttons for a note on how it was answered."""
    stored = hitl_request.original_agent_output or {}
    channel = str(stored.get("channel") or "")
    ts = str(stored.get("ts") or "")
    if not channel or not ts:
        return
    message = str(internals(hitl_request).get("message") or "")
    try:
        slack.call_slack(
            token,
            "chat.update",
            {
                "channel": channel,
                "ts": ts,
                "text": slack.update_text(message),
                "blocks": slack.answered_blocks(message, note),
            },
        )
    except slack.SlackApiError as exc:
        logger.warning("Could not update answered Slack message %s: %s", ts, exc)


def heym_note(hitl_request: HITLRequest) -> str:
    """What the Slack message says after an answer in Heym, or when nobody answered."""
    if hitl_request.status == "expired":
        return ":hourglass: Nobody answered in time. This request has ended."
    by = slack.escape_text(hitl_request.decided_by_name or "")
    signature = f" by {by}" if by else ""
    if hitl_request.decision == "refuse" and internals(hitl_request).get("canDecline"):
        return f"{_DECLINED} {by or 'somebody'} in Heym"
    if hitl_request.decision == "refuse":
        return f":no_entry: Rejected in Heym{signature}"
    if hitl_request.decision == "edit" and is_approval_step(hitl_request.original_agent_output):
        return f":white_check_mark: Approved with a changed text in Heym{signature}"
    if hitl_request.decision in ("edit", "changes"):
        wanted = hitl_request.edited_text or str((hitl_request.answer or {}).get("note") or "")
        detail = f": {slack.escape_text(wanted)}" if wanted else ""
        return f":pencil2: Changes requested in Heym{signature}{detail}"
    choice = (hitl_request.answer or {}).get("choice")
    if isinstance(choice, dict):
        label = slack.escape_text(str(choice.get("label") or ""))
        return f":ballot_box_with_check: *{label}* chosen in Heym{signature}"
    return f":white_check_mark: Answered in Heym{signature}"


async def _request_in_slack(request_id: uuid.UUID) -> tuple[HITLRequest, str] | None:
    """A request that a Slack step asks, with the token of the bot that posted it."""
    async with async_session_maker() as db:
        hitl_request = await db.get(HITLRequest, request_id)
        if hitl_request is None or not internals(hitl_request):
            return None
        config = await bot_credential(db, str(internals(hitl_request).get("credentialId") or ""))
    return (hitl_request, config.bot_token) if config is not None else None


async def close_slack_message(request_id: uuid.UUID) -> None:
    """Take the buttons off the Slack message of a request that Heym closed."""
    found = await _request_in_slack(request_id)
    if found is None:
        return
    hitl_request, token = found
    await asyncio.to_thread(replace_buttons, token, hitl_request, heym_note(hitl_request))


async def remind_in_slack(request_id: uuid.UUID) -> None:
    """Say under the message that it still waits, to the people who may answer."""
    found = await _request_in_slack(request_id)
    if found is None:
        return
    hitl_request, token = found
    posted = hitl_request.original_agent_output or {}
    channel, ts = str(posted.get("channel") or ""), str(posted.get("ts") or "")
    if hitl_request.status != "pending" or not channel or not ts:
        return
    people = [f"<@{user_id}>" for user_id in internals(hitl_request).get("allowedUsers") or []]
    try:
        await asyncio.to_thread(
            slack.post_message,
            token,
            channel,
            " ".join([":bell:", *people, "This still waits for an answer."]),
            thread_ts=str(posted.get("threadTs") or ts),
            # A thread nobody has written in yet notifies nobody.
            reply_broadcast=True,
        )
    except slack.SlackApiError as exc:
        logger.warning("Could not remind about Slack message %s: %s", ts, exc)


async def ask_again_in_slack(request_id: uuid.UUID) -> None:
    """Post the question once more; the first message lost its buttons when its time was up."""
    found = await _request_in_slack(request_id)
    if found is None or found[0].status != "pending":
        return
    hitl_request, token = found
    stored = hitl_request.original_agent_output
    thread_ts = str(stored.get("threadTs") or "")
    try:
        posted = await asyncio.to_thread(
            slack.post_message,
            token,
            str(stored.get("channel") or ""),
            str(internals(hitl_request).get("message") or ""),
            thread_ts="" if thread_ts == stored.get("ts") else thread_ts,
            blocks=slack.question_blocks(internals(hitl_request)),
        )
    except slack.SlackApiError as exc:
        logger.warning("Could not ask again in Slack for request %s: %s", request_id, exc)
        return
    asked = {**stored, **posted}
    async with async_session_maker() as db:
        kept = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == request_id, HITLRequest.status == "pending")
            .values(original_agent_output=asked)
        )
        await db.commit()
        answered = None if kept.rowcount == 1 else await db.get(HITLRequest, request_id)
    if answered is not None:
        # Answered in Heym while Slack took the message.
        answered.original_agent_output = asked
        await asyncio.to_thread(replace_buttons, token, answered, heym_note(answered))
