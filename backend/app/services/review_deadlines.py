"""What happens to a request nobody answers: a reminder, its end, and asking once more.

The scheduler runs a pass on the main instance. Every change claims its request with a
conditional UPDATE, so an answer given at the same moment counts as a whole or not at all.

A request that ran out more than a week ago is left alone. It is from before requests ended by
themselves, and cancelling its run or deleting its workflow still closes it.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

from sqlalchemy import DateTime, and_, literal, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import ExecutionHistory, HITLRequest
from app.db.session import async_session_maker
from app.services.pending_review_cancel import end_waiting_history, reopen_history
from app.services.review_list import EXPIRED, last_asked_at
from app.services.review_notify import after_notify, before_notify, has_notify_branch
from app.services.run_history_encryption import unseal_in_place
from app.services.slack_interactions import (
    ask_again_in_slack,
    close_slack_message,
    remind_in_slack,
)
from app.services.workflow_executor import execute_hitl_notification_branch

logger = logging.getLogger(__name__)

_PASS_LIMIT = 50
_LEFT_ALONE_AFTER = timedelta(days=7)
_WAITS = HITLRequest.status == "pending"


def _in_words(duration: timedelta) -> str:
    minutes = max(1, round(duration / timedelta(minutes=1)))
    hours = round(minutes / 60)
    if minutes < 120:
        count, unit = minutes, "minute"
    elif hours % 24:
        count, unit = hours, "hour"
    else:
        count, unit = hours // 24, "day"
    return f"{count} {unit}" if count == 1 else f"{count} {unit}s"


async def run_review_deadlines() -> int:
    """One pass: end what ran out, then remind. Never raises; returns how many it ended."""
    now = datetime.now(timezone.utc)
    try:
        async with async_session_maker() as db:
            ended = await db.scalars(
                select(HITLRequest.id)
                .where(
                    _WAITS,
                    HITLRequest.expires_at <= now,
                    HITLRequest.expires_at > now - _LEFT_ALONE_AFTER,
                )
                .order_by(HITLRequest.expires_at)
                .limit(_PASS_LIMIT)
            )
            due = await db.scalars(
                select(HITLRequest.id)
                .where(_WAITS, _needs_reminder(now))
                .order_by(HITLRequest.remind_at)
                .limit(_PASS_LIMIT)
            )
            ended_ids, due_ids = list(ended), list(due)
    except Exception:
        logger.exception("Could not look for unanswered requests")
        return 0
    closed = [await _attempt(end_request, request_id) for request_id in ended_ids]
    for request_id in due_ids:
        await _attempt(remind, request_id)
    return sum(closed)


async def _attempt(step: Callable[[uuid.UUID], Awaitable[bool]], request_id: uuid.UUID) -> bool:
    try:
        return await step(request_id)
    except Exception:
        logger.exception("%s failed for request %s", step.__name__, request_id)
        return False


async def end_request(request_id: uuid.UUID) -> bool:
    """Close a request whose time is up, and the run that waits for it. False if it does not."""
    async with async_session_maker() as db:
        ended = (
            await db.execute(
                update(HITLRequest)
                .where(
                    HITLRequest.id == request_id,
                    _WAITS,
                    HITLRequest.expires_at <= datetime.now(timezone.utc),
                )
                .values(status=EXPIRED)
                .returning(
                    HITLRequest.workflow_id,
                    HITLRequest.execution_history_id,
                    (HITLRequest.expires_at - last_asked_at).label("waited"),
                )
            )
        ).one_or_none()
        if ended is None:
            return False
        reason = f"Nobody answered within {_in_words(ended.waited)}, so the run ended."
        await end_waiting_history(
            db,
            workflow_id=ended.workflow_id,
            execution_id=ended.execution_history_id,
            outputs={"error": reason},
        )
        await db.commit()

    # A board card chain parked on this request would otherwise wait forever.
    from app.services.board_run_service import resume_card_chain

    await resume_card_chain(ended.execution_history_id)
    await close_slack_message(request_id)
    return True


def _needs_reminder(now: datetime) -> ColumnElement[bool]:
    return and_(
        HITLRequest.remind_at <= now,
        HITLRequest.reminded_at.is_(None),
        HITLRequest.expires_at > now,
    )


async def remind(request_id: uuid.UUID) -> bool:
    """Tell people once more, everywhere the step told them. False when it is not due."""
    now = datetime.now(timezone.utc)
    async with async_session_maker() as db:
        claimed = await db.execute(
            update(HITLRequest)
            .where(
                HITLRequest.id == request_id,
                HITLRequest.status == "pending",
                _needs_reminder(now),
            )
            .values(reminded_at=now)
        )
        await db.commit()
    if claimed.rowcount != 1:
        return False
    await remind_in_slack(request_id)
    await run_notify_branch_again(request_id, reminder=True)
    return True


async def run_notify_branch_again(request_id: uuid.UUID, *, reminder: bool) -> None:
    """Run the step's notify branch once more for a question that still waits.

    The run then continues from after this pass of the branch, as it does after the first one.
    An answer given meanwhile wins: it continues from what was stored before.
    """
    from app.api.workflows import get_credentials_context
    from app.services.global_variables_service import get_global_variables_context

    async with async_session_maker() as db:
        request = await db.get(HITLRequest, request_id)
        if request is None or request.status != "pending":
            return
        stored = copy.deepcopy(request.execution_snapshot or {})
        if not has_notify_branch(stored):
            return
        owner_id = uuid.UUID(str(stored["credentials_owner_id"]))
        credentials_context = await get_credentials_context(db, owner_id)
        global_variables_context = await get_global_variables_context(db, owner_id)
    asked = (stored.get("node_outputs") or {}).get(stored["paused_node_id"]) or {}
    trace_user = stored.get("trace_user_id")
    ran = await asyncio.to_thread(
        execute_hitl_notification_branch,
        snapshot=before_notify(stored),
        pending_output={
            **asked,
            "expiresAt": request.expires_at.isoformat(),
            "reminder": reminder,
        },
        credentials_context=credentials_context,
        global_variables_context=global_variables_context,
        trace_user_id=uuid.UUID(str(trace_user)) if trace_user else None,
    )
    async with async_session_maker() as db:
        kept = await db.execute(
            update(HITLRequest)
            .where(HITLRequest.id == request_id, HITLRequest.status == "pending")
            .values(execution_snapshot=after_notify(stored, ran["resume_snapshot"]))
        )
        if kept.rowcount != 1:
            return
        history = await db.get(ExecutionHistory, request.execution_history_id, with_for_update=True)
        if history is not None and history.status == "pending":
            await unseal_in_place(db, history)
            history.node_results = [*history.node_results, *ran["node_results"]]
        await db.commit()


async def ask_again(db: AsyncSession, request_id: uuid.UUID) -> bool:
    """Let a request that ended without an answer wait again, for as long as the first time.

    Commits. False when it has not ended. ``announce_again`` then tells people about it.
    """
    now = datetime.now(timezone.utc)
    later = literal(now, DateTime(timezone=True)) - last_asked_at
    reopened = (
        await db.execute(
            update(HITLRequest)
            .where(
                HITLRequest.id == request_id,
                or_(
                    HITLRequest.status == EXPIRED,
                    and_(HITLRequest.status == "pending", HITLRequest.expires_at <= now),
                ),
            )
            .values(
                status="pending",
                asked_at=now,
                expires_at=HITLRequest.expires_at + later,
                remind_at=HITLRequest.remind_at + later,
                reminded_at=None,
            )
            .returning(
                HITLRequest.execution_history_id,
                HITLRequest.agent_node_id,
                HITLRequest.agent_label,
                HITLRequest.expires_at,
            )
        )
    ).one_or_none()
    if reopened is None:
        return False
    await reopen_history(
        db,
        execution_id=reopened.execution_history_id,
        node_id=reopened.agent_node_id,
        node_label=reopened.agent_label,
        expires_at=reopened.expires_at,
    )
    await db.commit()
    return True


async def announce_again(request_id: uuid.UUID) -> None:
    """Tell people about a request that waits again."""
    await ask_again_in_slack(request_id)
    await run_notify_branch_again(request_id, reminder=False)
