"""The temporary workflow a one-time run in Chat works with.

Chat does a one-time job, such as sending one email, with a real workflow, because credentials,
nodes and expressions then work as everywhere else. The row has the kind `temporary`, no list shows
it, and it goes as soon as the run is over. Its run stays in History (`one_time_run_record`).

A run that stops for a person keeps its workflow until the person answered, and a process that goes
away leaves one behind. `clean_up_temporary_workflows` removes both.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ExecutionHistory, RunHistory, Workflow
from app.services.chat_run_once import DoneStep, EarlierAttempts, done_steps, unclear_steps
from app.services.one_time_run_record import (
    CONVERSATION_KEY,
    ONE_TIME_RUN,
    TEMPORARY_WORKFLOW_KIND,
    one_time_run,
)
from app.services.workflow_lifecycle import (
    close_expired_reviews,
    has_unfinished_workflow_executions,
    release_analytics_snapshots,
)

logger = logging.getLogger(__name__)

# Long enough that no turn can still be between saving the workflow and starting its run.
CLEANUP_AFTER = timedelta(hours=1)


def new_temporary_workflow(owner_id: uuid.UUID, config: Mapping[str, Any]) -> Workflow:
    """A workflow for one run. An interrupted run is never started again by itself."""
    return Workflow(
        id=uuid.uuid4(),
        name=config["name"],
        description=config.get("description"),
        owner_id=owner_id,
        kind=TEMPORARY_WORKFLOW_KIND,
        nodes=config["nodes"],
        edges=config["edges"],
        auto_recover_runs=False,
    )


async def delete_temporary_workflow(db: AsyncSession, workflow: Workflow) -> None:
    """Delete the workflow with its runs; the caller commits."""
    await release_analytics_snapshots(db, workflow.id)
    await db.delete(workflow)


async def earlier_attempts(
    db: AsyncSession,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    *,
    since: datetime,
    agreed_at: datetime,
) -> EarlierAttempts:
    """What was already tried for the job that has been going on since `since`.

    A run that worked ends a job, so nothing before the latest one counts.
    """
    rows = await db.execute(
        select(RunHistory.status, RunHistory.steps, RunHistory.started_at)
        .where(
            RunHistory.user_id == user_id,
            RunHistory.run_type == ONE_TIME_RUN,
            RunHistory.started_at >= since,
            RunHistory.inputs[CONVERSATION_KEY].as_string() == str(conversation_id),
        )
        .order_by(RunHistory.started_at.desc())
    )
    found: list[DoneStep] = []
    unclear = False
    for status, steps, started_at in rows:
        done = done_steps(steps or [])
        if done and status == "success":
            break
        found += done
        unclear |= started_at >= agreed_at and bool(unclear_steps(steps or []))
    return EarlierAttempts(found, unclear)


async def clean_up_temporary_workflows(db: AsyncSession, *, now: datetime | None = None) -> int:
    """Delete temporary workflows nothing waits for any more, keeping their runs in History."""
    before = (now or datetime.now(timezone.utc)) - CLEANUP_AFTER
    ids = await db.scalars(
        select(Workflow.id)
        .where(Workflow.kind == TEMPORARY_WORKFLOW_KIND, Workflow.created_at < before)
        .order_by(Workflow.created_at)
    )
    deleted = 0
    for workflow_id in ids.all():
        try:
            deleted += await _clean_up(db, workflow_id)
        except Exception:
            await db.rollback()
            logger.exception("Could not delete temporary workflow %s", workflow_id)
    return deleted


async def _clean_up(db: AsyncSession, workflow_id: uuid.UUID) -> bool:
    await close_expired_reviews(db, workflow_id)
    if await has_unfinished_workflow_executions(db, workflow_id):
        return False
    workflow = await db.get(Workflow, workflow_id)
    if workflow is None:
        return False
    runs = await db.scalars(
        select(ExecutionHistory).where(ExecutionHistory.workflow_id == workflow_id)
    )
    for run in runs.all():
        inputs = run.inputs if isinstance(run.inputs, dict) else {}
        db.add(
            one_time_run(
                user_id=workflow.owner_id,
                name=workflow.name,
                conversation_id=None,
                inputs=inputs.get("body", inputs),
                outputs=run.outputs,
                node_results=run.node_results or [],
                status=run.status,
                execution_time_ms=run.execution_time_ms,
                started_at=run.started_at,
                trigger_source=run.trigger_source,
            )
        )
    await delete_temporary_workflow(db, workflow)
    await db.commit()
    return True
