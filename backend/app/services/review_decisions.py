"""One way to answer a request, wherever the answer comes from.

Heym's screens, the chat, the review link and Slack all store a decision here: what was decided,
by whom and where. The claim in ``hitl_service`` lets exactly one of them win.
"""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import HITLRequest, User
from app.services.hitl_service import build_hitl_resolved_output, claim_hitl_request_for_decision
from app.services.review_question import (
    KIND_CHOICE,
    KIND_FORM,
    ReviewAnswerError,
    ReviewQuestion,
    form_values,
    picked_option,
    stored_question,
)

ACCEPT = "accept"
EDIT = "edit"
REFUSE = "refuse"
CHANGES = "changes"
ANSWER = "answer"

MAX_PLACE_ID = 64
IN_SLACK = "slack"
IN_CHAT = "chat"
BY_LINK = "link"

_WANTS = {
    KIND_CHOICE: "This request asks for a choice. Pick one of the answers.",
    KIND_FORM: "This request asks for information. Fill in the form.",
}


@dataclass(frozen=True)
class DecidedBy:
    """Who answered. With only an id, the account's name is stored."""

    user_id: uuid.UUID | None = None
    name: str = ""


@dataclass(frozen=True)
class DecidedIn:
    """Where the answer was given: the kind of place, and which one."""

    kind: str
    id: str = ""


@dataclass(frozen=True)
class Decision:
    """What an answer leaves on the request."""

    decision: str
    edited_text: str | None = None
    refusal_reason: str | None = None
    answer: dict | None = None
    # Replaces the paused step's stored output; a Slack step reads its answer from there.
    step_output: dict | None = None


def question_of(hitl_request: HITLRequest) -> ReviewQuestion:
    """What a loaded request asks."""
    return stored_question(hitl_request.question, _slack_step(hitl_request))


def _slack_step(hitl_request: HITLRequest) -> dict | None:
    """The message record of a Slack step; an approval step that also asks in Slack is not one."""
    output = hitl_request.original_agent_output
    if not isinstance(output, dict) or "_approval" in output:
        return None
    internals = output.get("_slack")
    return internals if isinstance(internals, dict) else None


def _refused(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=detail)


def _answer(question: ReviewQuestion, choice: str | None, values: dict | None) -> dict:
    if question.kind not in _WANTS:
        raise _refused("This request waits for an approval, not for an answer.")
    try:
        if question.kind == KIND_CHOICE:
            option = picked_option(question, choice)
            return {"choice": {"label": option.label, "value": option.value}}
        return {"values": form_values(question, values)}
    except ReviewAnswerError as exc:
        raise _refused(str(exc)) from exc


def _with_slack_answer(hitl_request: HITLRequest, answer: dict, by_name: str) -> dict | None:
    if _slack_step(hitl_request) is None:
        return None
    output = copy.deepcopy(hitl_request.original_agent_output)
    output["_slack"]["answer"] = {**answer, "user": {"id": "", "name": by_name}, "in": "heym"}
    return output


def decision_from_heym(
    hitl_request: HITLRequest,
    action: str,
    *,
    edited_text: str | None = None,
    refusal_reason: str | None = None,
    note: str | None = None,
    choice: str | None = None,
    values: dict | None = None,
    by_name: str = "",
) -> Decision:
    """Check an answer given in Heym against what the request asks.

    A choice or a form never passes empty: approving one used to send the flow nothing. It is
    stored as an accepted request with its answer, as Slack stores it.
    """
    question = question_of(hitl_request)
    if action == ANSWER:
        answer = _answer(question, choice, values)
        return Decision(
            ACCEPT, answer=answer, step_output=_with_slack_answer(hitl_request, answer, by_name)
        )
    if action == REFUSE:
        return Decision(REFUSE, refusal_reason=(refusal_reason or "").strip() or None)
    if question.kind in _WANTS:
        raise _refused(_WANTS[question.kind])
    if action == CHANGES:
        wanted = (note or "").strip()
        if not wanted:
            raise _refused("Write what should change.")
        if not question.can_request_changes:
            raise _refused("This request cannot be sent back for changes. Approve or reject it.")
        if _slack_step(hitl_request) is not None:
            # A Slack step stores what its own "Request changes" button stores.
            return Decision(EDIT, edited_text=wanted)
        return Decision(CHANGES, answer={"note": wanted})
    if action == EDIT:
        if not question.can_edit and _slack_step(hitl_request) is None:
            raise _refused("There is no text to change here. Approve or reject the request.")
        edited = (edited_text or "").strip()
        if not edited:
            raise _refused("edited_text is required for edit action")
        return Decision(EDIT, edited_text=edited)
    return Decision(ACCEPT)


async def _name_of(db: AsyncSession, by: DecidedBy) -> str | None:
    """The name to store with the answer.

    Read before the claim and passed as a value: after an UPDATE that sets the name from a
    subquery, the loaded request no longer knows it, and reading it would start a query
    outside an await.
    """
    if by.name or by.user_id is None:
        return by.name or None
    return await db.scalar(select(User.name).where(User.id == by.user_id))


async def store_decision(
    db: AsyncSession,
    hitl_request: HITLRequest,
    decision: Decision,
    *,
    by: DecidedBy,
    place: DecidedIn,
) -> bool:
    """Close the request with this decision. False when somebody else was first."""
    claimed = await claim_hitl_request_for_decision(
        db,
        hitl_request,
        decision=decision.decision,
        edited_text=decision.edited_text,
        refusal_reason=decision.refusal_reason,
        original_agent_output=decision.step_output,
        record={
            "answer": decision.answer,
            "decided_by_user_id": by.user_id,
            "decided_by_name": await _name_of(db, by),
            "decided_in": place.kind,
            "decided_in_id": place.id[:MAX_PLACE_ID] or None,
        },
    )
    if not claimed:
        return False
    # The claim is exclusive, so nothing below can race another answer.
    if decision.step_output is not None:
        hitl_request.original_agent_output = decision.step_output
    hitl_request.decision = decision.decision
    hitl_request.edited_text = decision.edited_text
    hitl_request.refusal_reason = decision.refusal_reason
    hitl_request.answer = decision.answer
    hitl_request.status = "resolved"
    hitl_request.resolved_at = datetime.now(timezone.utc)
    hitl_request.resume_error = None
    hitl_request.resolved_output = build_hitl_resolved_output(hitl_request)
    await db.commit()
    return True
