"""Board chain execution: payload building, sequential chain runner, enqueueing."""

import asyncio
import logging
import uuid
from collections.abc import Iterable
from concurrent.futures import CancelledError
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm.exc import ObjectDeletedError

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.workflows import (
    _persist_global_variables_from_execution,
    collect_referenced_workflows,
    get_credentials_context,
)
from app.db.models import (
    ActiveWorkflowExecution,
    Board,
    BoardCard,
    BoardCardActivity,
    BoardCardRun,
    BoardColumn,
    BoardColumnWorkflow,
    ExecutionHistory,
    User,
    Workflow,
)
from app.db.session import async_session_maker
from app.services.acting_user import actor_inputs, without_actor
from app.services.board_attachment_service import load_card_attachments
from app.services.board_mapper_service import (
    board_mapper_is_configured,
    build_workflow_inputs,
    humanize_output,
)
from app.services.codex_followup_service import (
    is_codex_pending_execution,
    persist_pending_codex_followup_execution,
)
from app.services.execution_cancellation import (
    ACTIVE_EXECUTION_STALE_AFTER_SECONDS,
    RECOVERY_STALE_AFTER_SECONDS,
    clear_execution,
    register_execution,
)
from app.services.global_variables_service import get_global_variables_context
from app.services.hitl_service import build_default_public_base_url, persist_pending_hitl_execution
from app.services.run_history_encryption import open_run_payload_or_placeholders
from app.services.workflow_access import user_has_workflow_access
from app.services.workflow_executor import (
    WorkflowCancelledError,
    WorkflowTimeoutError,
    _to_json_compatible,
    execute_workflow,
)

logger = logging.getLogger(__name__)

MAX_HISTORY_ENTRIES = 200
ACTIVE_RUN_STATUSES = ("running", "pending")
_OUTPUT_SNIPPET_LIMIT = 500
_RESTART_RUN_ERROR = "Server restarted during execution"
_ABANDONED_RUN_ERROR = "Execution is no longer running"
WORKFLOW_NOT_SHARED_ERROR = "This workflow is not shared with the user who started the run"


def run_as_user_id(actor_user_id: uuid.UUID | None, board: Any) -> uuid.UUID:
    """The user a board run executes as: whoever started it.

    A board run uses that user's credentials, global variables and workflow access, the
    same as a run they start from the editor. ``None`` only comes from a run row written
    before runs recorded who started them; such a chain keeps the board owner it started with.
    """
    return actor_user_id if actor_user_id is not None else board.owner_id


def live_execution_conditions() -> tuple[Any, ...]:
    """The one definition of a live execution, shared by every query that needs it."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=ACTIVE_EXECUTION_STALE_AFTER_SECONDS)
    return (
        ActiveWorkflowExecution.heartbeat_at >= cutoff,
        ActiveWorkflowExecution.cancel_requested_at.is_(None),
    )


async def live_board_execution_ids(db, execution_ids: Iterable[uuid.UUID | None]) -> set[uuid.UUID]:
    """Return the ids among ``execution_ids`` whose execution is still live."""
    candidates = {execution_id for execution_id in execution_ids if execution_id is not None}
    if not candidates:
        return set()
    result = await db.execute(
        select(ActiveWorkflowExecution.execution_id).where(
            ActiveWorkflowExecution.execution_id.in_(candidates),
            *live_execution_conditions(),
        )
    )
    return set(result.scalars().all())


def board_run_is_dead(
    run: BoardCardRun, live_execution_ids: set[uuid.UUID], *, now: datetime | None = None
) -> bool:
    """Whether anything other than a run's own chain may settle it.

    Needs positive evidence: calling a live run dead both reports a failure that did
    not happen and releases the enqueue guard.
    """
    # Pending is parked on a human answer and has no active row by design.
    if run.status != "running":
        return False
    if run.active_execution_id in live_execution_ids:
        return False
    started_at = run.started_at
    if started_at is None:
        return False
    # register_execution queues the active row write, so a young run has none yet.
    now = now or datetime.now(timezone.utc)
    return (now - started_at) >= timedelta(seconds=RECOVERY_STALE_AFTER_SECONDS)


async def _settle_dead_runs(db, runs: list[BoardCardRun], *, reason: str, now: datetime) -> None:
    """Fail runs judged dead, but only while they are still labelled running.

    The judgement comes from a snapshot taken before the write. A chain publishing its
    own result in between has to win, and it can: the active row is dropped as soon as
    the workflow returns, while the run stays ``running`` until the output activity
    (an LLM call) is built and committed. Re-checking the status in the WHERE makes
    Postgres skip any row the chain has since settled itself.
    """
    if not runs:
        return
    await db.execute(
        update(BoardCardRun)
        .where(
            BoardCardRun.id.in_([run.id for run in runs]),
            BoardCardRun.status == "running",
        )
        .values(status="failed", error=reason, finished_at=now)
    )


async def _settle_stuck_card(db, card_id: uuid.UUID) -> None:
    """Fail a card whose runs have all been settled, while it still says running."""
    await db.execute(
        update(BoardCard)
        .where(BoardCard.id == card_id, BoardCard.run_status == "running")
        .values(run_status="failed")
    )


async def blocking_card_runs(
    db, card_id: uuid.UUID, *, now: datetime | None = None
) -> list[BoardCardRun]:
    """Runs that still stop new work on a card.

    When nothing is blocking, dead leftovers are settled here so the status column
    stops lying to every other reader of it.
    """
    runs = (
        (
            await db.execute(
                select(BoardCardRun).where(
                    BoardCardRun.card_id == card_id,
                    BoardCardRun.status.in_(ACTIVE_RUN_STATUSES),
                )
            )
        )
        .scalars()
        .all()
    )
    if not runs:
        return []
    live = await live_board_execution_ids(db, [run.active_execution_id for run in runs])
    now = now or datetime.now(timezone.utc)
    dead: list[BoardCardRun] = []
    blocking: list[BoardCardRun] = []
    for run in runs:
        (dead if board_run_is_dead(run, live, now=now) else blocking).append(run)
    if blocking:
        return blocking
    await _settle_dead_runs(db, dead, reason=_ABANDONED_RUN_ERROR, now=now)
    # Run and card settle together or not at all: reconciliation only ever looks at
    # cards that still have a running run, so a card left behind here is stuck for good.
    await _settle_stuck_card(db, card_id)
    return []


# The planning gate is positional, not name-based: the leftmost column (index 0) and
# the column immediately to its right (index 1) run their chain then wait for a human.
# From index 2 on, a successful chain cascades the card to the right. Column labels
# (Backlog / Planning / Development / …) are defaults only — renaming or deleting
# "Planning" does not move the gate.
GATE_COLUMN_INDEX = 2

# The event loop only keeps weak references to tasks, so a fire-and-forget
# ``create_task`` result can be garbage-collected mid-flight. Hold strong
# references here until each chain task finishes.
_BACKGROUND_CHAIN_TASKS: set[asyncio.Task] = set()


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None


def build_card_payload(
    *,
    card: Any,
    board: Any,
    from_column_name: str | None,
    to_column_name: str,
    comments: list[Any],
    history: list[Any],
    previous_runs: list[Any],
    chain_position: int,
    chain_length: int,
    previous_workflow_outputs: list[dict],
    rerun: bool,
    attachments: list[dict] | None = None,
) -> dict:
    """Build the standard workflow ``inputs`` payload for a board card run."""
    recent_history = history[-MAX_HISTORY_ENTRIES:]
    return {
        "triggered_by": "board",
        "rerun": rerun,
        "card": {
            "id": str(card.id),
            "title": card.title,
            "content": card.content,
            "metadata": card.card_metadata or {},
            # Resolved at run time: documents carry their extracted text, images their URL.
            "attachments": attachments or [],
            "comments": [
                {
                    "author": activity.author_type,
                    "content": activity.content,
                    "created_at": _iso(activity.created_at),
                }
                for activity in comments
            ],
            "history": [
                {
                    "kind": activity.kind,
                    "content": activity.content,
                    "created_at": _iso(activity.created_at),
                }
                for activity in recent_history
            ],
            "previous_outputs": [
                {
                    "workflow_name": run.workflow_name,
                    "output": run.output or {},
                    "finished_at": _iso(run.finished_at),
                }
                for run in previous_runs
            ],
        },
        "board": {"id": str(board.id), "name": board.name},
        "move": (
            {"from_column": from_column_name, "to_column": to_column_name} if not rerun else None
        ),
        "chain": {
            "position": chain_position,
            "length": chain_length,
            "previous_workflow_outputs": previous_workflow_outputs,
        },
    }


def _output_snippet(outputs: dict) -> str:
    text = outputs.get("text") if isinstance(outputs, dict) else None
    if not isinstance(text, str) or not text:
        text = str(outputs)
    return text[:_OUTPUT_SNIPPET_LIMIT]


async def _load_card_context(db, card_id: uuid.UUID) -> dict[str, Any] | None:
    """Load card, board, comments, history and completed previous runs."""
    card = await db.get(BoardCard, card_id)
    if card is None:
        return None
    board = await db.get(Board, card.board_id)
    column = await db.get(BoardColumn, card.column_id)
    activities = (
        (
            await db.execute(
                select(BoardCardActivity)
                .where(BoardCardActivity.card_id == card_id)
                .order_by(BoardCardActivity.created_at)
            )
        )
        .scalars()
        .all()
    )
    previous_runs = (
        (
            await db.execute(
                select(BoardCardRun)
                .where(BoardCardRun.card_id == card_id, BoardCardRun.status == "success")
                .order_by(BoardCardRun.started_at)
            )
        )
        .scalars()
        .all()
    )
    return {
        "card": card,
        "board": board,
        "comments": [a for a in activities if a.kind == "comment"],
        "history": list(activities),
        "previous_runs": previous_runs,
        "attachments": await load_card_attachments(db, card),
        "from_column_name": None,
        "to_column_name": column.name if column is not None else "",
    }


async def _set_card_status(db, card_id: uuid.UUID, run_status: str) -> None:
    card = await db.get(BoardCard, card_id)
    if card is not None:
        card.run_status = run_status


def _next_link_index(links: list[dict], run: BoardCardRun) -> int:
    """Where a paused run's chain continues in the column's chain as it is now.

    People may edit the chain while a card waits on a review: removing or adding a link
    renumbers the positions, so the paused run's old position would skip a link or run
    one twice. Find its workflow, nearest the old position. If its link was removed, the
    link after it has moved into the old position, so continue there.
    """
    matches = [i for i, link in enumerate(links) if link["workflow_id"] == run.workflow_id]
    if not matches:
        return min(run.chain_position, len(links))
    return min(matches, key=lambda i: abs(i - run.chain_position)) + 1


async def _column_links(db, column_id: uuid.UUID) -> list[dict]:
    """The column's workflow chain, in run order."""
    rows = (
        await db.execute(
            select(BoardColumnWorkflow, Workflow.name)
            .join(Workflow, Workflow.id == BoardColumnWorkflow.workflow_id)
            .where(BoardColumnWorkflow.column_id == column_id)
            .order_by(BoardColumnWorkflow.position)
        )
    ).all()
    return [
        {"workflow_id": link.workflow_id, "workflow_name": name, "position": link.position}
        for link, name in rows
    ]


async def _record_output_activity(
    db,
    *,
    card_id: uuid.UUID,
    run: BoardCardRun,
    board: Any,
    workflow: Any,
    workflow_name: str,
    outputs: dict,
    column_instructions: str | None,
) -> None:
    """Add the run's output as a card activity.

    The activity shows readable prose/markdown (the board mapper humanizes it), not a raw
    JSON dump. The raw output stays on the run row and in the activity's ``data``.
    """
    activity_text = _output_snippet(outputs)
    if board_mapper_is_configured(board):
        humanized = await humanize_output(
            db,
            board=board,
            workflow=workflow,
            outputs=outputs,
            column_ai_instructions=column_instructions,
            session_id=str(card_id),
        )
        if humanized:
            activity_text = humanized
    db.add(
        BoardCardActivity(
            card_id=card_id,
            kind="output",
            author_type="agent",
            content=activity_text,
            data={"workflow_name": workflow_name, "output": outputs},
            run_id=run.id,
        )
    )


async def _run_chain(
    *,
    card_id: uuid.UUID,
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    links: list[dict],
    move: dict | None,
    rerun: bool,
    actor_user_id: uuid.UUID | None,
    allow_advance: bool = True,
    session_factory=async_session_maker,
    start_index: int = 0,
    chain_length: int | None = None,
    initial_outputs: list[dict] | None = None,
    first_run_id: uuid.UUID | None = None,
) -> None:
    """Execute a column's workflow chain for a card, sequentially, off the request path.

    ``links`` may be the tail of a chain (when resuming after a HITL/Codex pause), in which
    case ``start_index`` is the position of its first link and ``chain_length`` the length of
    the full chain, so run rows keep reporting "step n of m" over the original chain.

    ``first_run_id`` is set when ``enqueue_card_chain`` already created and committed the
    first run row as part of claiming the card: that row is reused here instead of creating
    a duplicate, since the claim's whole point is for the row to exist before this task runs.

    ``actor_user_id`` is the user who started the chain (see ``run_as_user_id``). Every link
    runs as them, and a link whose workflow they cannot reach fails without running.
    """
    total = chain_length if chain_length is not None else len(links)
    chain_outputs: list[dict] = list(initial_outputs or [])
    try:
        async with session_factory() as db:
            chain_column = await db.get(BoardColumn, column_id)
            column_instructions = getattr(chain_column, "ai_instructions", None)
            for index, link in enumerate(links):
                position = start_index + index
                run = (
                    await db.get(BoardCardRun, first_run_id)
                    if index == 0 and first_run_id
                    else None
                )
                if run is None:
                    run = BoardCardRun(
                        card_id=card_id,
                        column_id=column_id,
                        workflow_id=link["workflow_id"],
                        workflow_name=link["workflow_name"],
                        chain_position=position,
                        chain_length=total,
                        status="running",
                    )
                    db.add(run)
                    await db.flush()

                context = await _load_card_context(db, card_id)
                workflow = await db.get(Workflow, link["workflow_id"])
                if context is None or workflow is None:
                    run.status = "failed"
                    run.error = "Card or workflow no longer exists"
                    run.finished_at = datetime.now(timezone.utc)
                    await _abort_remaining(
                        db, card_id, column_id, links, index + 1, start_index, total
                    )
                    await _set_card_status(db, card_id, "failed")
                    await db.commit()
                    return

                board = context["board"]
                run_as = run_as_user_id(actor_user_id, board)
                run.actor_user_id = run_as
                if not await user_has_workflow_access(db, workflow, run_as):
                    # Checked before input mapping, so nothing about the workflow runs.
                    run.status = "failed"
                    run.error = WORKFLOW_NOT_SHARED_ERROR
                    run.finished_at = datetime.now(timezone.utc)
                    db.add(
                        BoardCardActivity(
                            card_id=card_id,
                            kind="event",
                            author_type="system",
                            content=(
                                f"{link['workflow_name']} did not run: it is not shared with "
                                "the user who started the run"
                            ),
                            data={"error": WORKFLOW_NOT_SHARED_ERROR},
                            run_id=run.id,
                        )
                    )
                    await _abort_remaining(
                        db, card_id, column_id, links, index + 1, start_index, total
                    )
                    await _set_card_status(db, card_id, "failed")
                    await db.commit()
                    return

                inputs = build_card_payload(
                    card=context["card"],
                    board=board,
                    from_column_name=(move or {}).get("from_column"),
                    to_column_name=(move or {}).get("to_column") or context["to_column_name"],
                    comments=context["comments"],
                    history=context["history"],
                    previous_runs=context["previous_runs"],
                    chain_position=position,
                    chain_length=total,
                    previous_workflow_outputs=chain_outputs,
                    rerun=rerun,
                    attachments=context.get("attachments") or [],
                )

                if board_mapper_is_configured(board):
                    try:
                        inputs = await build_workflow_inputs(
                            db,
                            board=board,
                            column_ai_instructions=column_instructions,
                            available_context=inputs,
                            workflow=workflow,
                        )
                    except Exception as exc:  # noqa: BLE001 - a mapper failure fails this link
                        run.status = "failed"
                        run.error = f"Input mapping failed: {exc}"
                        run.finished_at = datetime.now(timezone.utc)
                        db.add(
                            BoardCardActivity(
                                card_id=card_id,
                                kind="event",
                                author_type="system",
                                content=f"{link['workflow_name']} input mapping failed",
                                data={"error": str(exc)},
                                run_id=run.id,
                            )
                        )
                        await _abort_remaining(
                            db, card_id, column_id, links, index + 1, start_index, total
                        )
                        await _set_card_status(db, card_id, "failed")
                        await db.commit()
                        return

                # After the mapper: a model writes those inputs, and must not name the actor.
                actor = await db.get(User, actor_user_id) if actor_user_id else None
                inputs = {**without_actor(inputs), **actor_inputs(actor)}

                workflow_cache = await collect_referenced_workflows(
                    db, workflow.nodes, actor_user_id=run_as
                )
                credentials_context = await get_credentials_context(db, run_as)
                global_variables_context = await get_global_variables_context(db, run_as)
                public_base_url = build_default_public_base_url()
                execution_id = run.id
                cancel_event = register_execution(
                    workflow_id=workflow.id,
                    execution_id=execution_id,
                    inputs=inputs,
                    trigger_source="board",
                    actor_user_id=run_as,
                )
                run.active_execution_id = execution_id
                await db.commit()
                try:
                    result = await asyncio.to_thread(
                        execute_workflow,
                        workflow_id=workflow.id,
                        nodes=workflow.nodes,
                        edges=workflow.edges,
                        inputs=inputs,
                        workflow_cache=workflow_cache,
                        credentials_context=credentials_context,
                        global_variables_context=global_variables_context,
                        trace_user_id=run_as,
                        actor_user_id=run_as,
                        public_base_url=public_base_url,
                        cancel_event=cancel_event,
                        execution_id=str(execution_id),
                        llm_session_id=str(card_id),
                    )
                except Exception as exc:  # noqa: BLE001 - one bad link fails the chain, not the app
                    run.status = "failed"
                    run.active_execution_id = None
                    run.error = str(exc)
                    run.finished_at = datetime.now(timezone.utc)
                    db.add(
                        BoardCardActivity(
                            card_id=card_id,
                            kind="event",
                            author_type="system",
                            content=f"{link['workflow_name']} failed",
                            data={"error": str(exc)},
                            run_id=run.id,
                        )
                    )
                    await _abort_remaining(
                        db, card_id, column_id, links, index + 1, start_index, total
                    )
                    await _set_card_status(db, card_id, "failed")
                    await db.commit()
                    return
                finally:
                    clear_execution(execution_id)
                if result.allow_downstream_pending:
                    try:
                        # Off the loop: joining blocks until the branch finishes.
                        await asyncio.to_thread(result.join_allow_downstream)
                    except WorkflowTimeoutError as exc:
                        logger.warning(
                            "Board run %s allowDownstream timed out: %s", execution_id, exc
                        )
                        result.status = "error"
                        if hasattr(result, "outputs") and isinstance(result.outputs, dict):
                            result.outputs.setdefault(
                                "error", str(exc) or "Workflow execution timed out"
                            )
                    except (WorkflowCancelledError, CancelledError, asyncio.CancelledError):
                        logger.info("Board run %s allowDownstream cancelled", execution_id)
                        result.status = "cancelled"
                    except Exception as exc:
                        logger.exception(
                            "Board run %s allowDownstream failed unexpectedly", execution_id
                        )
                        result.status = "error"
                        if hasattr(result, "outputs") and isinstance(result.outputs, dict):
                            result.outputs.setdefault("error", str(exc))

                if result.status == "pending":
                    # A Codex question and a HITL review are different pauses with different
                    # answer UIs and resume paths; persist each as its own kind.
                    persist_pending = (
                        persist_pending_codex_followup_execution
                        if is_codex_pending_execution(result)
                        else persist_pending_hitl_execution
                    )
                    history_entry, _ = await persist_pending(
                        db=db,
                        workflow=workflow,
                        enriched_inputs=inputs,
                        execution_result=result,
                        trigger_source="board",
                        credentials_owner_id=run_as,
                        trace_user_id=run_as,
                        public_base_url=public_base_url,
                        history_entry_id=execution_id,
                    )
                    history_entry.executed_by_user_id = actor_user_id
                    run.status = "pending"
                    run.active_execution_id = None
                    run.execution_history_id = history_entry.id
                    run.finished_at = datetime.now(timezone.utc)
                    db.add(
                        BoardCardActivity(
                            card_id=card_id,
                            kind="event",
                            author_type="system",
                            content=f"{link['workflow_name']} is waiting for a human answer",
                            data={"execution_history_id": str(history_entry.id)},
                            run_id=run.id,
                        )
                    )
                    # The chain resumes from the next link once the human answers; see
                    # ``resume_card_chain``.
                    await _set_card_status(db, card_id, "pending")
                    await db.commit()
                    return

                history_entry = ExecutionHistory(
                    id=execution_id,
                    workflow_id=workflow.id,
                    inputs=_to_json_compatible(inputs),
                    outputs=_to_json_compatible(result.outputs),
                    node_results=_to_json_compatible(result.node_results),
                    status=result.status,
                    execution_time_ms=result.execution_time_ms,
                    trigger_source="board",
                    executed_by_user_id=actor_user_id,
                )
                db.add(history_entry)
                await db.flush()
                # Run counts stay on the board owner's analytics, whoever started the run.
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=board.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status=result.status,
                    execution_time_ms=result.execution_time_ms,
                )
                await _persist_global_variables_from_execution(
                    db,
                    run_as,
                    workflow.nodes,
                    workflow_cache,
                    _to_json_compatible(result.node_results),
                    result.sub_workflow_executions,
                )

                outputs = _to_json_compatible(result.outputs) or {}
                run.execution_history_id = history_entry.id
                run.active_execution_id = None
                run.finished_at = datetime.now(timezone.utc)

                if result.status != "success":
                    run.status = "failed"
                    run.error = f"Workflow finished with status {result.status}"
                    db.add(
                        BoardCardActivity(
                            card_id=card_id,
                            kind="event",
                            author_type="system",
                            content=f"{link['workflow_name']} failed",
                            data={"status": result.status},
                            run_id=run.id,
                        )
                    )
                    await _abort_remaining(
                        db, card_id, column_id, links, index + 1, start_index, total
                    )
                    await _set_card_status(db, card_id, "failed")
                    await db.commit()
                    return

                run.status = "success"
                run.output = outputs
                # Clears any failure a concurrent settle wrote before this commit.
                run.error = None
                await _record_output_activity(
                    db,
                    card_id=card_id,
                    run=run,
                    board=board,
                    workflow=workflow,
                    workflow_name=link["workflow_name"],
                    outputs=outputs,
                    column_instructions=column_instructions,
                )
                chain_outputs.append({"workflow_name": link["workflow_name"], "output": outputs})
                await db.commit()

            await _set_card_status(db, card_id, "success")
            await db.commit()
        if allow_advance:
            # Run never bypasses the positional planning gate — only a comment does
            # (answer_card_comment passes ignore_gate=True). Follow-up runs in the
            # gate columns stay put until the human answers.
            await _auto_advance(
                card_id=card_id,
                board_id=board_id,
                from_column_id=column_id,
                actor_user_id=actor_user_id,
                session_factory=session_factory,
            )
    except Exception as exc:  # noqa: BLE001 - chain must never crash the server
        logger.exception("Board chain failed for card %s: %s", card_id, exc)
        try:
            async with session_factory() as db:
                await _fail_open_runs(db, card_id, str(exc))
                await _set_card_status(db, card_id, "failed")
                await db.commit()
        except Exception:  # noqa: BLE001
            logger.exception("Failed to record board chain failure for card %s", card_id)


async def _abort_remaining(
    db,
    card_id: uuid.UUID,
    column_id: uuid.UUID,
    links: list[dict],
    start_index: int,
    position_offset: int = 0,
    chain_length: int | None = None,
) -> None:
    total = chain_length if chain_length is not None else len(links)
    for index in range(start_index, len(links)):
        db.add(
            BoardCardRun(
                card_id=card_id,
                column_id=column_id,
                workflow_id=links[index]["workflow_id"],
                workflow_name=links[index]["workflow_name"],
                chain_position=position_offset + index,
                chain_length=total,
                status="skipped",
                finished_at=datetime.now(timezone.utc),
            )
        )


async def _fail_open_runs(db, card_id: uuid.UUID, error: str) -> None:
    runs = (
        (
            await db.execute(
                select(BoardCardRun).where(
                    BoardCardRun.card_id == card_id, BoardCardRun.status == "running"
                )
            )
        )
        .scalars()
        .all()
    )
    for run in runs:
        run.status = "failed"
        run.error = error
        run.active_execution_id = None
        run.finished_at = datetime.now(timezone.utc)


async def resume_card_chain(
    execution_history_id: uuid.UUID, *, session_factory=async_session_maker
) -> None:
    """Continue a board chain that paused on a HITL review or a Codex question.

    Called by the HITL / Codex follow-up resume paths once they finish re-running the
    execution. Finds the paused ``BoardCardRun`` by its execution history, records the
    outcome on the card, then runs the rest of that column's chain and auto-advances.
    A no-op for executions that no board started. Never raises.
    """
    try:
        async with session_factory() as db:
            run = (
                (
                    await db.execute(
                        select(BoardCardRun).where(
                            BoardCardRun.execution_history_id == execution_history_id,
                            BoardCardRun.status == "pending",
                        )
                    )
                )
                .scalars()
                .first()
            )
            if run is None:
                return
            history = await db.get(ExecutionHistory, execution_history_id)
            card = await db.get(BoardCard, run.card_id)
            column = await db.get(BoardColumn, run.column_id)
            if history is None or card is None or column is None:
                return
            if history.status == "pending":
                # The resume hit another question; the card keeps waiting.
                return

            board = await db.get(Board, card.board_id)
            workflow = await db.get(Workflow, run.workflow_id)
            links = await _column_links(db, column.id)
            next_index = _next_link_index(links, run)
            remaining = links[next_index:]
            run.finished_at = datetime.now(timezone.utc)

            if history.status != "success":
                run.status = "failed"
                run.error = f"Workflow finished with status {history.status}"
                db.add(
                    BoardCardActivity(
                        card_id=card.id,
                        kind="event",
                        author_type="system",
                        content=f"{run.workflow_name} failed",
                        data={"status": history.status},
                        run_id=run.id,
                    )
                )
                await _abort_remaining(db, card.id, column.id, remaining, 0, next_index, len(links))
                card.run_status = "failed"
                await db.commit()
                return

            outputs = (await open_run_payload_or_placeholders(db, history)).outputs
            run.status = "success"
            run.output = outputs
            await _record_output_activity(
                db,
                card_id=card.id,
                run=run,
                board=board,
                workflow=workflow,
                workflow_name=run.workflow_name,
                outputs=outputs,
                column_instructions=getattr(column, "ai_instructions", None),
            )

            # The rest of the chain runs as the user who started it, not the one who
            # answered the review.
            actor_user_id = run.actor_user_id
            if remaining:
                card.run_status = "running"
                await db.commit()
                _spawn_chain(
                    card_id=card.id,
                    board_id=card.board_id,
                    column_id=column.id,
                    links=remaining,
                    move=None,
                    rerun=False,
                    actor_user_id=actor_user_id,
                    start_index=next_index,
                    chain_length=len(links),
                    initial_outputs=[{"workflow_name": run.workflow_name, "output": outputs}],
                )
                return

            card.run_status = "success"
            board_id = card.board_id
            column_id = column.id
            card_id = card.id
            await db.commit()

        await _auto_advance(
            card_id=card_id,
            board_id=board_id,
            from_column_id=column_id,
            actor_user_id=actor_user_id,
            session_factory=session_factory,
        )
    except Exception:  # noqa: BLE001 - a resume must never crash the answering request
        logger.exception("Board chain resume failed for execution %s", execution_history_id)


async def answer_card_comment(db, *, card, column, board, actor_user_id: uuid.UUID) -> bool:
    """A user comment on a card waiting at the planning gate is its answer.

    The gate column's chain has already run and asked its questions, so the answer does not
    re-run it: it releases the gate and the card flows on to the right. No-op for cards past
    the gate, for cards whose chain never completed here, or while a run is still active.
    The chains the card then runs run as ``actor_user_id``, the user who answered.
    """
    columns = (
        (
            await db.execute(
                select(BoardColumn.id)
                .where(BoardColumn.board_id == board.id)
                .order_by(BoardColumn.position)
            )
        )
        .scalars()
        .all()
    )
    if column.id not in columns or columns.index(column.id) >= GATE_COLUMN_INDEX:
        return False

    if await blocking_card_runs(db, card.id):
        return False

    # Only a card whose gate chain actually finished is waiting for an answer.
    answered = (
        await db.execute(
            select(BoardCardRun.id).where(
                BoardCardRun.card_id == card.id,
                BoardCardRun.column_id == column.id,
                BoardCardRun.status == "success",
            )
        )
    ).first()
    if answered is None:
        return False

    # A board without auto-advance keeps the answered card in its column.
    if not getattr(board, "auto_advance", True):
        return False

    # Flip to running before the response returns so the board shows the card as active
    # right away; the next column's chain takes over from there.
    card.run_status = "running"
    await db.commit()
    await _auto_advance(
        card_id=card.id,
        board_id=board.id,
        from_column_id=column.id,
        actor_user_id=actor_user_id,
        ignore_gate=True,
    )
    return True


ENQUEUE_STARTED = "started"
ENQUEUE_BLOCKED = "blocked"
ENQUEUE_NO_CHAIN = "no_chain"


async def enqueue_card_chain(
    db,
    *,
    card,
    column,
    board,
    move: dict | None,
    rerun: bool,
    actor_user_id: uuid.UUID,
    allow_advance: bool = True,
) -> str:
    """Claim the card for a new chain and start it, inside this request's own transaction.

    The chain, and every chain the card auto-advances into from it, runs as
    ``actor_user_id``: the user who moved or ran the card.

    Returns ``ENQUEUE_BLOCKED`` when the card already has an active run, ``ENQUEUE_NO_CHAIN``
    when the column has no workflow chain, or ``ENQUEUE_STARTED`` once the chain is spawned.
    Callers that only care whether a chain is now running can still do
    ``enqueue_card_chain(...) == ENQUEUE_STARTED``; the old boolean is deliberately not
    accepted as a direct substitute for ``ENQUEUE_BLOCKED`` vs ``ENQUEUE_NO_CHAIN`` meant
    two different things to a caller like ``move_card``.

    The card row is locked for the rest of this transaction before the block check, so two
    requests for the same card (concurrent, or back to back) serialize on it: the loser's
    block check runs after the winner's commit, so it always sees the winner's run. The
    first run row is created and committed here too, before the background task is ever
    spawned, so the claim does not depend on the task having started: without this, two
    sequential requests could both pass the check while the first task was still queued.
    """
    locked = (
        await db.execute(select(BoardCard.id).where(BoardCard.id == card.id).with_for_update())
    ).first()
    if locked is None:
        return ENQUEUE_BLOCKED
    await db.refresh(card)
    if await blocking_card_runs(db, card.id):
        return ENQUEUE_BLOCKED
    links = await _column_links(db, column.id)
    if not links:
        # No chain on this column. A card moved forward must still keep flowing right,
        # so pass it through to the next column (and the last one).
        if allow_advance and not rerun:
            # _auto_advance opens its own session and updates this same card row, so
            # the FOR UPDATE lock taken above must be released first: holding it while
            # awaiting a second session that needs the same row is a self-deadlock
            # Postgres cannot detect (only one side is ever blocked inside Postgres,
            # the other is just an in-process await), so it hangs until the worker
            # restarts instead of erroring out.
            await db.commit()
            await _auto_advance(
                card_id=card.id,
                board_id=board.id,
                from_column_id=column.id,
                actor_user_id=actor_user_id,
            )
        return ENQUEUE_NO_CHAIN
    first_link = links[0]
    first_run = BoardCardRun(
        card_id=card.id,
        column_id=column.id,
        workflow_id=first_link["workflow_id"],
        workflow_name=first_link["workflow_name"],
        chain_position=0,
        chain_length=len(links),
        status="running",
        actor_user_id=actor_user_id,
    )
    db.add(first_run)
    card.run_status = "running"
    await db.commit()
    _spawn_chain(
        card_id=card.id,
        board_id=board.id,
        column_id=column.id,
        links=links,
        move=move,
        rerun=rerun,
        actor_user_id=actor_user_id,
        allow_advance=allow_advance,
        first_run_id=first_run.id,
    )
    return ENQUEUE_STARTED


def _spawn_chain(
    *,
    card_id: uuid.UUID,
    board_id: uuid.UUID,
    column_id: uuid.UUID,
    links: list[dict],
    move: dict | None,
    rerun: bool,
    actor_user_id: uuid.UUID | None,
    allow_advance: bool = True,
    start_index: int = 0,
    chain_length: int | None = None,
    initial_outputs: list[dict] | None = None,
    first_run_id: uuid.UUID | None = None,
) -> None:
    """Start a chain run as a background task, holding a strong reference to it."""
    task = asyncio.create_task(
        _run_chain(
            card_id=card_id,
            board_id=board_id,
            column_id=column_id,
            links=links,
            move=move,
            rerun=rerun,
            actor_user_id=actor_user_id,
            allow_advance=allow_advance,
            start_index=start_index,
            chain_length=chain_length,
            initial_outputs=initial_outputs,
            first_run_id=first_run_id,
        )
    )
    _BACKGROUND_CHAIN_TASKS.add(task)
    task.add_done_callback(_BACKGROUND_CHAIN_TASKS.discard)


async def _reindex_column(db, column_id: uuid.UUID) -> None:
    result = await db.execute(
        select(BoardCard)
        .where(BoardCard.column_id == column_id)
        .order_by(BoardCard.position, BoardCard.updated_at)
    )
    for index, card in enumerate(result.scalars().all()):
        card.position = index


async def _settle_card_if_idle(db, card: BoardCard) -> None:
    """When a card is moved out of auto-advance or cascade ends without a chain, settle its
    status to success if no runs are currently active on it. Never overwrites 'failed'
    produced by dead-run cleanup."""
    if card.run_status != "running":
        return
    blocking = await blocking_card_runs(db, card.id)
    if blocking:
        return
    await db.refresh(card)
    if card.run_status == "running":
        card.run_status = "success"
        await db.commit()
    elif card.run_status == "failed":
        await db.commit()


async def _auto_advance(
    *,
    card_id: uuid.UUID,
    board_id: uuid.UUID,
    from_column_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    session_factory=async_session_maker,
    ignore_gate: bool = False,
) -> None:
    """After a successful chain, move the card to the next column (to the right) and run
    that column's chain. Empty columns are passed through; the cascade continues until the
    last column. Never raises (best-effort automation). The next chain runs as
    ``actor_user_id``, the user who started the cascade.

    The planning gate is positional: a card in the leftmost column or the one to its
    right never cascades on its own. That second column runs its chain, then waits for
    a human answer. Auto-advance only applies from the third column onward.
    """
    try:
        async with session_factory() as db:
            enabled = (
                await db.execute(
                    select(Board.auto_advance)
                    .where(Board.id == board_id)
                    .with_for_update(read=True, key_share=True)
                )
            ).scalar_one_or_none()
            if not enabled:
                # The board keeps cards where people put them: settle a card a caller
                # flipped to running for the cascade, and move nothing.
                try:
                    settled = await db.get(
                        BoardCard, card_id, with_for_update=True, populate_existing=True
                    )
                except ObjectDeletedError:
                    return
                if settled is not None:
                    await _settle_card_if_idle(db, settled)
                return
            try:
                card = await db.get(
                    BoardCard, card_id, with_for_update=True, populate_existing=True
                )
            except ObjectDeletedError:
                return
            if card is None:
                return
            if card.column_id != from_column_id:
                # A person moved the card while this chain ran: it stays where they put
                # it. Advancing from the old column would pull it back into the cascade.
                # If the move did not start another chain (or moved to a chain-less column),
                # settle the card so it does not stay stuck in 'running'.
                await _settle_card_if_idle(db, card)
                return
            columns = (
                (
                    await db.execute(
                        select(BoardColumn)
                        .where(BoardColumn.board_id == board_id)
                        .order_by(BoardColumn.position)
                    )
                )
                .scalars()
                .all()
            )
            ids = [c.id for c in columns]
            if from_column_id not in ids:
                await _settle_card_if_idle(db, card)
                return
            from_index = ids.index(from_column_id)
            if not ignore_gate and from_index < GATE_COLUMN_INDEX:
                # Leftmost + its right neighbor: run, then wait for the human.
                await _settle_card_if_idle(db, card)
                return
            prev_name = columns[from_index].name
            current_column_id = from_column_id
            for target_col_info in columns[from_index + 1 :]:
                board_exists = (
                    await db.execute(
                        select(Board.id)
                        .where(Board.id == board_id)
                        .with_for_update(read=True, key_share=True)
                    )
                ).scalar_one_or_none()
                if board_exists is None:
                    return
                target = (
                    await db.execute(
                        select(BoardColumn)
                        .where(
                            BoardColumn.id == target_col_info.id,
                            BoardColumn.board_id == board_id,
                        )
                        .with_for_update(read=True, key_share=True)
                    )
                ).scalar_one_or_none()
                if target is None:
                    continue
                try:
                    card = await db.get(
                        BoardCard, card_id, with_for_update=True, populate_existing=True
                    )
                except ObjectDeletedError:
                    return
                if card is None or card.column_id != current_column_id:
                    # A person moved or deleted the card while this cascade ran: it stays
                    # where they put it. Advancing further would pull it back into the cascade.
                    if card is not None:
                        await _settle_card_if_idle(db, card)
                    return
                old_column_id = card.column_id
                card.column_id = target.id
                # Top of the new column, like a person's move; the reindex below makes it 0.
                card.position = -1
                await _reindex_column(db, old_column_id)
                await _reindex_column(db, target.id)
                db.add(
                    BoardCardActivity(
                        card_id=card_id,
                        kind="event",
                        author_type="system",
                        content=f"Auto-advanced from {prev_name} to {target.name}",
                        data={
                            "from_column_id": str(old_column_id),
                            "to_column_id": str(target.id),
                            "auto": True,
                        },
                    )
                )

                link_rows = (
                    await db.execute(
                        select(BoardColumnWorkflow, Workflow.name)
                        .join(Workflow, Workflow.id == BoardColumnWorkflow.workflow_id)
                        .where(BoardColumnWorkflow.column_id == target.id)
                        .order_by(BoardColumnWorkflow.position)
                    )
                ).all()
                if link_rows:
                    links = [
                        {
                            "workflow_id": link.workflow_id,
                            "workflow_name": name,
                            "position": link.position,
                        }
                        for link, name in link_rows
                    ]
                    card.run_status = "running"
                    await db.commit()
                    _spawn_chain(
                        card_id=card_id,
                        board_id=board_id,
                        column_id=target.id,
                        links=links,
                        move={"from_column": prev_name, "to_column": target.name},
                        rerun=False,
                        actor_user_id=actor_user_id,
                    )
                    return
                await db.commit()
                current_column_id = target.id
                prev_name = target.name

            # The cascade ran out of columns without finding a chain to start, so the card
            # is not executing anything and must not stay marked as running.
            try:
                settled = await db.get(
                    BoardCard, card_id, with_for_update=True, populate_existing=True
                )
            except ObjectDeletedError:
                return
            if settled is not None:
                await _settle_card_if_idle(db, settled)
    except Exception:  # noqa: BLE001 - auto-advance must never break a completed chain
        logger.exception("Board auto-advance failed for card %s", card_id)


async def sync_recovered_board_run(
    execution_history_id: uuid.UUID, *, session_factory=async_session_maker
) -> None:
    """Apply a recovered workflow result to its board run and continue the chain."""
    try:
        async with session_factory() as db:
            run = await db.get(BoardCardRun, execution_history_id)
            if run is None:
                return
            history = await db.get(ExecutionHistory, execution_history_id)
            card = await db.get(BoardCard, run.card_id)
            column = await db.get(BoardColumn, run.column_id)
            if history is None or card is None or column is None:
                return

            # The chain stamps this the moment it publishes an outcome of its own, so a
            # result that is already on the board must not be applied a second time:
            # the tail of the chain would run again. Reconciliation leaves it null, so
            # a run it settled can still be corrected here.
            if run.execution_history_id is not None:
                return

            board = await db.get(Board, card.board_id)
            workflow = (
                await db.get(Workflow, run.workflow_id) if run.workflow_id is not None else None
            )
            links = await _column_links(db, column.id)
            next_index = _next_link_index(links, run)
            remaining = links[next_index:]
            # The rest of the chain keeps running as the user who started it.
            actor_user_id = run.actor_user_id
            run.execution_history_id = history.id
            run.active_execution_id = None
            run.finished_at = datetime.now(timezone.utc)

            if history.status == "pending":
                run.status = "pending"
                run.error = None
                card.run_status = "pending"
                await db.commit()
                return

            if history.status == "skipped":
                # Recovery was switched off for this workflow, so nothing failed. The
                # card goes back to idle rather than red, and stays re-runnable.
                run.status = "skipped"
                run.error = None
                db.add(
                    BoardCardActivity(
                        card_id=card.id,
                        kind="event",
                        author_type="system",
                        content=f"{run.workflow_name} was not resumed after a restart",
                        data={"status": history.status, "recovered": True},
                        run_id=run.id,
                    )
                )
                await _abort_remaining(
                    db,
                    card.id,
                    column.id,
                    remaining,
                    0,
                    next_index,
                    len(links),
                )
                card.run_status = "idle"
                await db.commit()
                return

            if history.status != "success":
                run.status = "failed"
                run.error = f"Workflow finished with status {history.status}"
                db.add(
                    BoardCardActivity(
                        card_id=card.id,
                        kind="event",
                        author_type="system",
                        content=f"{run.workflow_name} failed after recovery",
                        data={"status": history.status, "recovered": True},
                        run_id=run.id,
                    )
                )
                await _abort_remaining(
                    db,
                    card.id,
                    column.id,
                    remaining,
                    0,
                    next_index,
                    len(links),
                )
                card.run_status = "failed"
                await db.commit()
                return

            outputs = (await open_run_payload_or_placeholders(db, history)).outputs
            run.status = "success"
            run.output = outputs
            run.error = None
            if board is not None:
                await _record_output_activity(
                    db,
                    card_id=card.id,
                    run=run,
                    board=board,
                    workflow=workflow,
                    workflow_name=run.workflow_name,
                    outputs=outputs,
                    column_instructions=column.ai_instructions,
                )

            if remaining:
                previous_outputs: list[dict] = []
                chain = history.inputs.get("chain") if isinstance(history.inputs, dict) else None
                if isinstance(chain, dict):
                    raw_previous_outputs = chain.get("previous_workflow_outputs")
                    if isinstance(raw_previous_outputs, list):
                        previous_outputs = [
                            output for output in raw_previous_outputs if isinstance(output, dict)
                        ]
                previous_outputs.append({"workflow_name": run.workflow_name, "output": outputs})
                card.run_status = "running"
                await db.commit()
                _spawn_chain(
                    card_id=card.id,
                    board_id=card.board_id,
                    column_id=column.id,
                    links=remaining,
                    move=None,
                    rerun=False,
                    actor_user_id=actor_user_id,
                    start_index=next_index,
                    chain_length=len(links),
                    initial_outputs=previous_outputs,
                )
                return

            card.run_status = "success"
            board_id = card.board_id
            column_id = column.id
            card_id = card.id
            await db.commit()

        await _auto_advance(
            card_id=card_id,
            board_id=board_id,
            from_column_id=column_id,
            actor_user_id=actor_user_id,
            session_factory=session_factory,
        )
    except Exception:  # noqa: BLE001 - board sync must never break generic recovery
        logger.exception("Recovered board run sync failed for execution %s", execution_history_id)


async def reconcile_orphaned_board_runs() -> None:
    """On startup, fail runs/cards left 'running' by a process that is really gone.

    Runs once per uvicorn worker and once per instance, so it fires while other
    processes are mid-chain: only runs with no live execution may be settled.
    """
    try:
        async with async_session_maker() as db:
            runs = (
                (await db.execute(select(BoardCardRun).where(BoardCardRun.status == "running")))
                .scalars()
                .all()
            )
            live = await live_board_execution_ids(db, [run.active_execution_id for run in runs])
            now = datetime.now(timezone.utc)
            # Partition before mutating: once a run's status is "failed" it no longer
            # reads as dead, so re-deriving the live side afterwards inverts the answer.
            orphaned: list[BoardCardRun] = []
            alive_card_ids: set[uuid.UUID] = set()
            for run in runs:
                if board_run_is_dead(run, live, now=now):
                    orphaned.append(run)
                else:
                    alive_card_ids.add(run.card_id)
            if not orphaned:
                return
            await _settle_dead_runs(db, orphaned, reason=_RESTART_RUN_ERROR, now=now)
            # A card keeps running while any of its other runs is still alive.
            for card_id in {run.card_id for run in orphaned} - alive_card_ids:
                await _settle_stuck_card(db, card_id)
            await db.commit()
            logger.info("Reconciled %d orphaned board runs", len(orphaned))
    except Exception:  # noqa: BLE001 - reconciliation must never block startup
        logger.exception("Board run reconciliation failed")
