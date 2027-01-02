import asyncio
import logging
import uuid
from concurrent.futures import CancelledError
from datetime import datetime, timedelta, timezone

from croniter import croniter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.workflows import (
    _persist_global_variables_from_execution,
    collect_referenced_workflows,
    get_credentials_context,
)
from app.config import settings
from app.db.models import ExecutionHistory, PortalSession, Workflow
from app.db.session import async_session_maker
from app.services import workflow_concurrency
from app.services.alerts.cleanup import cleanup_old_alert_events
from app.services.alerts.evaluator import evaluate_due_alerts
from app.services.cluster import registry, run_queue
from app.services.cluster.autoweight import apply_automatic_weighting
from app.services.cluster.dispatch import dispatch_workflow, log_offloaded_run
from app.services.cron_slot_state import (
    claim_cleanup_slot,
    claim_cron_slot,
    cleanup_cron_slot_claims,
    cleanup_old_cleanup_slot_claims,
    iso_week_slot,
)
from app.services.data_retention import apply_retention, retention_cutoff
from app.services.distributed_lock import lock_service
from app.services.execution_history_maintenance import reclaim_execution_history_toast
from app.services.global_variables_service import get_global_variables_context
from app.services.heym_event_service import (
    EVENT_WORKFLOW_DELETED,
    publish_event,
    workflow_event_payload,
)
from app.services.hitl_service import build_default_public_base_url, persist_pending_hitl_execution
from app.services.node_analytics_rollup import roll_up_node_analytics
from app.services.review_deadlines import run_review_deadlines
from app.services.schedule_events import skips_repeated_wall_time
from app.services.temporary_workflows import clean_up_temporary_workflows
from app.services.timezone_utils import get_configured_timezone
from app.services.workflow_edits import delete_expired_versions
from app.services.workflow_executor import (
    WorkflowCancelledError,
    WorkflowTimeoutError,
    _to_json_compatible,
)

logger = logging.getLogger("cron_scheduler")

EXECUTION_HISTORY_TOAST_RECLAIM_JOB = "execution_history_toast_reclaim"
TEMPORARY_WORKFLOW_CLEANUP_INTERVAL = timedelta(minutes=10)


class CronScheduler:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task | None = None
        self._last_check: dict[str, datetime] = {}
        # Claimed slots run as tasks so one long run never holds up the pass: other
        # workflows' slots, alerts and queue maintenance are checked meanwhile.
        self._slot_runs: dict[uuid.UUID, asyncio.Task] = {}
        # Each run in flight holds a database connection on the leader, so cap them.
        self._parallel_runs = asyncio.Semaphore(max(1, settings.cron_max_parallel_runs))
        self._last_cleanup_date: str | None = None
        self._next_temporary_workflow_cleanup = datetime.min.replace(tzinfo=timezone.utc)
        self._last_portal_session_cleanup_date: str | None = None
        self._last_workflow_version_cleanup_date: str | None = None
        self._last_refresh_token_cleanup_date: str | None = None
        self._last_data_retention_date: str | None = None
        self._last_file_access_token_cleanup_date: str | None = None
        self._last_response_cache_cleanup_date: str | None = None
        self._last_cron_slot_claim_cleanup_date: str | None = None
        self._last_alert_event_cleanup_date: str | None = None
        self._last_execution_history_toast_reclaim_week: str | None = None
        # Beside the pass like the slots: what a step does to remind people may take long.
        self._review_deadlines: asyncio.Task | None = None

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("Cron scheduler started (worker_id=%s)", lock_service.worker_id)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        beside = list(self._slot_runs.values())
        if self._review_deadlines is not None:
            beside.append(self._review_deadlines)
        for task in beside:
            task.cancel()
        await asyncio.gather(*beside, return_exceptions=True)
        logger.info("Cron scheduler stopped")

    async def _run_loop(self) -> None:
        while self._running:
            try:
                if not lock_service.is_leader:
                    await asyncio.sleep(5)
                    continue

                await self._check_and_execute()
                await self._maintain_run_queue()
                await self._apply_automatic_weighting()
                self._start_review_deadlines()
                await self._check_alerts()
                await self._check_node_analytics_rollup()
                await self._check_alert_event_cleanup()
                await self._check_scheduled_deletion_cleanup()
                await self._check_temporary_workflow_cleanup()
                await self._check_portal_session_cleanup()
                await self._check_workflow_version_cleanup()
                await self._check_refresh_token_cleanup()
                await self._check_data_retention()
                await self._check_file_access_token_cleanup()
                await self._check_response_cache_cleanup()
                await self._check_cron_slot_claim_cleanup()
                await self._check_execution_history_toast_reclaim()
            except Exception as e:
                logger.exception("Error in cron scheduler loop: %s", e)
            await asyncio.sleep(30)

    async def _check_and_execute(self) -> None:
        async with async_session_maker() as db:
            workflows = await self._get_workflows_with_cron(db)
            tz = get_configured_timezone()
            now = datetime.now(tz)

            for workflow in workflows:
                if workflow.id in self._slot_runs:
                    # One run per workflow at a time, as when the pass waited for it:
                    # its next slots stay due until this run ends.
                    continue
                claimed_runs = 0
                cron_nodes = self._find_cron_nodes(workflow.nodes)
                for node in cron_nodes:
                    cron_expr = node.get("data", {}).get("cronExpression", "")
                    if not cron_expr:
                        continue

                    node_id = node.get("id", "")
                    node_key = f"{workflow.id}_{node_id}"
                    try:
                        slot = self._due_slot(cron_expr, now, node_key)
                        if slot is not None:
                            claimed = await claim_cron_slot(
                                workflow_id=workflow.id,
                                node_id=node_id,
                                slot_at=slot,
                                worker_id=lock_service.worker_id,
                            )
                            if claimed is None:
                                # Database error: no worker has run this slot, so
                                # leave it due for the next pass.
                                continue
                            # Settle the slot either way: a lost claim means another
                            # worker owns this run, and retrying next pass would only
                            # risk a duplicate.
                            self.mark_slot_handled(node_key, slot)
                            if claimed:
                                claimed_runs += 1
                            else:
                                logger.debug(
                                    "Cron slot %s for %s already claimed by another worker",
                                    slot.isoformat(),
                                    node_key,
                                )
                    except Exception as e:
                        logger.error(
                            "Error checking cron for workflow %s node %s: %s",
                            workflow.id,
                            node.get("id"),
                            e,
                        )
                if claimed_runs:
                    # Cron nodes of one workflow due in the same pass run one after
                    # another in a single task, as the pass used to run them.
                    self._start_slot_run(workflow, claimed_runs)

    async def _get_workflows_with_cron(self, db: AsyncSession) -> list[Workflow]:
        result = await db.execute(select(Workflow))
        all_workflows = result.scalars().all()
        return [w for w in all_workflows if self._has_cron_node(w.nodes)]

    def _has_cron_node(self, nodes: list[dict]) -> bool:
        return any(
            n.get("type") == "cron" and n.get("data", {}).get("active", True) is not False
            for n in nodes
        )

    def _find_cron_nodes(self, nodes: list[dict]) -> list[dict]:
        return [
            n
            for n in nodes
            if n.get("type") == "cron" and n.get("data", {}).get("active", True) is not False
        ]

    def _due_slot(self, cron_expr: str, now: datetime, node_key: str) -> datetime | None:
        """Return the scheduled slot this pass should run, or None.

        A slot is due when it has passed, this process has not handled it yet,
        and it is still inside the misfire grace window. Anything older is a
        backlog entry (paused scheduler, leadership handoff, restart) and is
        dropped instead of being replayed hours late.
        """
        try:
            schedule = croniter(cron_expr, now)
            prev_time = schedule.get_prev(datetime)
        except Exception as e:
            logger.error("Invalid cron expression '%s': %s", cron_expr, e)
            return None

        local_slot = prev_time.replace(tzinfo=now.tzinfo)
        if skips_repeated_wall_time(schedule, local_slot):
            # Clocks went back: a job at a fixed time runs once, at the first 02:30. The
            # Schedules tab lists the same slots (schedule_events.cron_occurrences).
            return None

        # Compare real instants. Two datetimes sharing one ZoneInfo compare and subtract
        # by wall clock, ignoring the UTC offset and fold, which loses the repeated hour
        # when clocks go back and misjudges lateness when they go forward.
        slot = local_slot.astimezone(timezone.utc)
        if self._last_check.get(node_key) == slot:
            return None

        lateness = (now.astimezone(timezone.utc) - slot).total_seconds()
        if lateness > settings.cron_misfire_grace_seconds:
            if self._last_check.get(node_key) is not None:
                logger.info(
                    "Skipping cron slot %s for %s: %.0fs late (grace %ss)",
                    slot.isoformat(),
                    node_key,
                    lateness,
                    settings.cron_misfire_grace_seconds,
                )
            self.mark_slot_handled(node_key, slot)
            return None

        return slot

    def mark_slot_handled(self, node_key: str, slot: datetime) -> None:
        """Record a slot as settled for this process so later passes skip it."""
        self._last_check[node_key] = slot

    def _start_slot_run(self, workflow: Workflow, runs: int = 1) -> None:
        """Run claimed slots without making the scheduler pass wait for them."""
        task = asyncio.create_task(self._run_slot(workflow, runs))
        self._slot_runs[workflow.id] = task

        def _forget(done: asyncio.Task, workflow_id: uuid.UUID = workflow.id) -> None:
            if self._slot_runs.get(workflow_id) is done:
                del self._slot_runs[workflow_id]

        task.add_done_callback(_forget)

    async def _run_slot(self, workflow: Workflow, runs: int = 1) -> None:
        """Execute claimed slots in order, each in its own session.

        The pass's session closes first. Waits for a free place under
        ``cron_max_parallel_runs`` before opening a session.
        """
        async with self._parallel_runs:
            for _ in range(runs):
                try:
                    async with async_session_maker() as db:
                        await self._execute_workflow(db, workflow)
                except Exception:
                    logger.exception("Cron run for workflow %s failed", workflow.id)

    async def _execute_workflow(self, db: AsyncSession, workflow: Workflow) -> None:
        logger.info("Executing workflow %s via cron trigger", workflow.id)
        try:
            workflow_cache = await collect_referenced_workflows(
                db, workflow.nodes, actor_user_id=workflow.owner_id
            )
            credentials_context = await get_credentials_context(db, workflow.owner_id)
            global_variables_context = await get_global_variables_context(db, workflow.owner_id)
            enriched_inputs = {"triggered_by": "cron"}
            public_base_url = build_default_public_base_url()

            from app.services.execution_cancellation import clear_execution, register_execution

            execution_id = uuid.uuid4()
            cancel_event = register_execution(
                workflow_id=workflow.id,
                execution_id=execution_id,
                inputs=enriched_inputs,
                # Same word the in-process path writes to history, or the same
                # run reads as two different trigger sources in the UI.
                trigger_source="cron",
                actor_user_id=workflow.owner_id,
            )
            try:
                # Off the event loop: a cron run can block for minutes, and this
                # worker still has to serve HTTP and keep its leader lock alive.
                result = await dispatch_workflow(
                    workflow_id=workflow.id,
                    nodes=workflow.nodes,
                    edges=workflow.edges,
                    inputs=enriched_inputs,
                    workflow_cache=workflow_cache,
                    trigger_source="cron",
                    credentials_owner_id=workflow.owner_id,
                    execution_id=execution_id,
                    run_in_thread=True,
                    credentials_context=credentials_context,
                    global_variables_context=global_variables_context,
                    trace_user_id=workflow.owner_id,
                    actor_user_id=workflow.owner_id,
                    public_base_url=public_base_url,
                    cancel_event=cancel_event,
                    timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
                    concurrency_limit=workflow.concurrency_limit,
                )
            finally:
                clear_execution(
                    execution_id, handle=getattr(cancel_event, "_execution_handle", None)
                )

            # An offloaded run's history is written where it ran, or by the
            # dispatcher itself when the queue retired it before it ran.
            if getattr(result, "history_written", False):
                log_offloaded_run(logger, workflow_id=workflow.id, trigger="cron", result=result)
                return
            if result.allow_downstream_pending:
                try:
                    # Off the loop too: joining blocks until the branch finishes.
                    await asyncio.to_thread(result.join_allow_downstream)
                except WorkflowTimeoutError as exc:
                    logger.warning("Cron run %s allowDownstream timed out: %s", execution_id, exc)
                    result.status = "error"
                    if hasattr(result, "outputs") and isinstance(result.outputs, dict):
                        result.outputs.setdefault(
                            "error", str(exc) or "Workflow execution timed out"
                        )
                except (WorkflowCancelledError, CancelledError, asyncio.CancelledError):
                    logger.info("Cron run %s allowDownstream cancelled", execution_id)
                    result.status = "cancelled"
                except Exception as exc:
                    logger.exception(
                        "Cron run %s allowDownstream failed unexpectedly", execution_id
                    )
                    result.status = "error"
                    if hasattr(result, "outputs") and isinstance(result.outputs, dict):
                        result.outputs.setdefault("error", str(exc))

            if result.status == "pending":
                history_entry, _ = await persist_pending_hitl_execution(
                    db=db,
                    workflow=workflow,
                    enriched_inputs=enriched_inputs,
                    execution_result=result,
                    trigger_source="cron",
                    credentials_owner_id=workflow.owner_id,
                    trace_user_id=workflow.owner_id,
                    public_base_url=public_base_url,
                    history_entry_id=execution_id,
                )
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=workflow.id,
                    owner_id=workflow.owner_id,
                    workflow_name_snapshot=workflow.name,
                    status=result.status,
                    execution_time_ms=result.execution_time_ms,
                    started_at=getattr(history_entry, "started_at", None),
                )
                await db.commit()
                logger.info(
                    "Workflow %s paused for human review via cron, history: %s",
                    workflow.id,
                    history_entry.id,
                )
                return

            history_entry = ExecutionHistory(
                id=execution_id,
                workflow_id=workflow.id,
                inputs=enriched_inputs,
                outputs=_to_json_compatible(result.outputs),
                node_results=_to_json_compatible(result.node_results),
                status=result.status,
                execution_time_ms=result.execution_time_ms,
                trigger_source="cron",
            )
            db.add(history_entry)
            await upsert_workflow_analytics_snapshot(
                db,
                workflow_id=workflow.id,
                owner_id=workflow.owner_id,
                workflow_name_snapshot=workflow.name,
                status=result.status,
                execution_time_ms=result.execution_time_ms,
            )

            for sub_exec in result.sub_workflow_executions:
                sub_history = ExecutionHistory(
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    inputs=_to_json_compatible(sub_exec.inputs),
                    outputs=_to_json_compatible(sub_exec.outputs),
                    node_results=_to_json_compatible(sub_exec.node_results),
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                    trigger_source=sub_exec.trigger_source,
                )
                db.add(sub_history)
                await upsert_workflow_analytics_snapshot(
                    db,
                    workflow_id=uuid.UUID(sub_exec.workflow_id),
                    owner_id=None,
                    workflow_name_snapshot=sub_exec.workflow_name or "Sub-workflow",
                    status=sub_exec.status,
                    execution_time_ms=sub_exec.execution_time_ms,
                )

            await _persist_global_variables_from_execution(
                db,
                workflow.owner_id,
                workflow.nodes,
                workflow_cache,
                _to_json_compatible(result.node_results),
                result.sub_workflow_executions,
            )

            await db.commit()
            logger.info(
                "Workflow %s executed successfully via cron, status: %s",
                workflow.id,
                result.status,
            )
        except Exception as e:
            logger.exception("Failed to execute workflow %s via cron: %s", workflow.id, e)

    def _start_review_deadlines(self) -> None:
        """Remind about unanswered requests and end old ones, one pass at a time."""
        if self._review_deadlines is None or self._review_deadlines.done():
            self._review_deadlines = asyncio.create_task(run_review_deadlines())

    async def _check_alerts(self) -> None:
        """Evaluate every alert that is due. Never lets one failure stop the loop."""
        try:
            fired = await evaluate_due_alerts()
            if fired:
                logger.info("Alert evaluation pass fired %s alert(s)", fired)
        except Exception as e:
            logger.exception("Error in alert evaluation pass: %s", e)

    async def _check_node_analytics_rollup(self) -> None:
        """Count finished runs' nodes into the Analytics node charts. Never stops the loop."""
        try:
            counted = await roll_up_node_analytics()
            if counted:
                logger.debug("Node analytics rollup counted %s run(s)", counted)
        except Exception as e:
            logger.exception("Error in node analytics rollup: %s", e)

    async def _check_alert_event_cleanup(self) -> None:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if self._last_alert_event_cleanup_date == today:
            return
        self._last_alert_event_cleanup_date = today
        try:
            async with async_session_maker() as db:
                await cleanup_old_alert_events(db)
        except Exception as e:
            logger.exception("Error cleaning up alert events: %s", e)

    async def _check_scheduled_deletion_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 23 and now.minute >= 59:
            if self._last_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="scheduled_deletion_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_scheduled_workflows()
                    self._last_cleanup_date = current_date
                else:
                    logger.debug("Scheduled deletion cleanup already handled by another worker")

    async def _check_temporary_workflow_cleanup(self) -> None:
        """Delete what one-time runs of Chat left behind, such as after an answered review."""
        now = datetime.now(timezone.utc)
        if now < self._next_temporary_workflow_cleanup:
            return
        self._next_temporary_workflow_cleanup = now + TEMPORARY_WORKFLOW_CLEANUP_INTERVAL
        async with async_session_maker() as db:
            deleted = await clean_up_temporary_workflows(db, now=now)
        if deleted:
            logger.info("Deleted %d temporary workflows", deleted)

    async def _cleanup_scheduled_workflows(self) -> None:
        from app.services.workflow_lifecycle import (
            close_expired_reviews,
            has_unfinished_workflow_executions,
        )

        async with async_session_maker() as db:
            result = await db.execute(
                select(Workflow).where(Workflow.scheduled_for_deletion.isnot(None))
            )
            scheduled_workflows = result.scalars().all()

            deleted_count = 0
            # Captured before each delete: the event reports a workflow whose row is gone.
            deleted_events: list[tuple[uuid.UUID, uuid.UUID, dict]] = []
            for workflow in scheduled_workflows:
                should_delete = self._should_delete_workflow(workflow)
                if should_delete:
                    # Commits on its own; run per workflow, right before its delete.
                    await close_expired_reviews(db, workflow.id)
                if should_delete and not await has_unfinished_workflow_executions(db, workflow.id):
                    logger.info(
                        "Deleting scheduled workflow %s (%s) - all start nodes deactivated",
                        workflow.id,
                        workflow.name,
                    )
                    if getattr(workflow, "kind", "workflow") == "workflow":
                        deleted_events.append(
                            (
                                workflow.id,
                                workflow.owner_id,
                                workflow_event_payload(workflow, actor_user_id=None),
                            )
                        )
                    await db.delete(workflow)
                    deleted_count += 1
                else:
                    logger.debug(
                        "Keeping scheduled workflow %s (%s) - active start nodes or unfinished runs",
                        workflow.id,
                        workflow.name,
                    )

            if deleted_count > 0:
                await db.commit()
                logger.info(
                    "Scheduled deletion cleanup completed: %d workflows deleted", deleted_count
                )
        # Like the delete endpoint, publish once the deletion is durable.
        for workflow_id, owner_id, payload in deleted_events:
            await publish_event(
                name=EVENT_WORKFLOW_DELETED,
                payload=payload,
                owner_id=owner_id,
                workflow_id=workflow_id,
                dedupe_key=f"{EVENT_WORKFLOW_DELETED}:{workflow_id}",
            )

    def _should_delete_workflow(self, workflow: Workflow) -> bool:
        nodes = workflow.nodes or []
        edges = workflow.edges or []

        if not nodes:
            return True

        target_node_ids = {edge.get("target") for edge in edges if edge.get("target")}
        start_nodes = [
            node
            for node in nodes
            if node.get("id") not in target_node_ids
            and node.get("type") not in ("sticky", "errorHandler")
        ]

        if not start_nodes:
            return False

        for node in start_nodes:
            node_data = node.get("data", {})
            if node_data.get("active", True) is not False:
                return False

        return True

    async def _check_portal_session_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 2 and now.minute >= 0:
            if self._last_portal_session_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="portal_session_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_expired_portal_sessions()
                    self._last_portal_session_cleanup_date = current_date
                else:
                    logger.debug("Portal session cleanup already handled by another worker")

    async def _cleanup_expired_portal_sessions(self) -> None:
        async with async_session_maker() as db:
            now = datetime.now(timezone.utc)
            result = await db.execute(select(PortalSession).where(PortalSession.expires_at < now))
            expired_sessions = result.scalars().all()

            deleted_count = 0
            for session in expired_sessions:
                await db.delete(session)
                deleted_count += 1

            if deleted_count > 0:
                await db.commit()
                logger.info(
                    "Portal session cleanup completed: %d expired sessions deleted", deleted_count
                )

    async def _check_workflow_version_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 2 and now.minute >= 0 and now.minute < 30:
            if self._last_workflow_version_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="workflow_version_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_old_workflow_versions()
                    self._last_workflow_version_cleanup_date = current_date
                else:
                    logger.debug("Workflow version cleanup already handled by another worker")

    async def _cleanup_old_workflow_versions(self) -> None:
        async with async_session_maker() as db:
            from datetime import timedelta

            cutoff_date = datetime.now(timezone.utc) - timedelta(days=7)
            deleted_count = await delete_expired_versions(db, cutoff_date)
            await db.commit()

            if deleted_count > 0:
                logger.info(
                    "Workflow version cleanup completed: %d old versions deleted (older than 7 days)",
                    deleted_count,
                )

    async def _check_refresh_token_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 3 and now.minute >= 0 and now.minute < 30:
            if self._last_refresh_token_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="refresh_token_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_expired_refresh_tokens()
                    self._last_refresh_token_cleanup_date = current_date
                else:
                    logger.debug("Refresh token cleanup already handled by another worker")

    async def _check_data_retention(self) -> None:
        """Delete history older than HEYM_DATA_RETENTION_DAYS, once a day after 05:00."""
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")
        if now.hour < 5 or self._last_data_retention_date == current_date:
            return
        self._last_data_retention_date = current_date
        if retention_cutoff() is None:
            return
        if not await claim_cleanup_slot(
            job_name="data_retention",
            slot_date=current_date,
            worker_id=lock_service.worker_id,
        ):
            logger.debug("Data retention already handled by another worker")
            return
        await apply_retention()

    async def _cleanup_expired_refresh_tokens(self) -> None:
        from app.services.auth import cleanup_expired_refresh_tokens

        async with async_session_maker() as db:
            deleted_count = await cleanup_expired_refresh_tokens(db)
            if deleted_count > 0:
                await db.commit()
                logger.info(
                    "Refresh token cleanup completed: %d expired tokens deleted", deleted_count
                )

    async def _check_file_access_token_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 3 and now.minute >= 30 and now.minute < 60:
            if self._last_file_access_token_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="file_access_token_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_expired_file_access_tokens()
                    self._last_file_access_token_cleanup_date = current_date
                else:
                    logger.debug("File access token cleanup already handled by another worker")

    async def _cleanup_expired_file_access_tokens(self) -> None:
        from app.db.models import FileAccessToken

        async with async_session_maker() as db:
            now = datetime.now(timezone.utc)
            result = await db.execute(
                select(FileAccessToken).where(
                    FileAccessToken.expires_at.isnot(None),
                    FileAccessToken.expires_at < now,
                )
            )
            expired_tokens = result.scalars().all()
            deleted_count = 0
            for token in expired_tokens:
                await db.delete(token)
                deleted_count += 1
            if deleted_count > 0:
                await db.commit()
                logger.info(
                    "File access token cleanup completed: %d expired tokens deleted",
                    deleted_count,
                )

    async def _check_response_cache_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 4 and now.minute >= 0 and now.minute < 30:
            if self._last_response_cache_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="response_cache_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_expired_response_cache()
                    self._last_response_cache_cleanup_date = current_date
                else:
                    logger.debug("Response cache cleanup already handled by another worker")

    async def _check_cron_slot_claim_cleanup(self) -> None:
        tz = get_configured_timezone()
        now = datetime.now(tz)
        current_date = now.strftime("%Y%m%d")

        if now.hour == 4 and now.minute >= 30 and now.minute < 60:
            if self._last_cron_slot_claim_cleanup_date != current_date:
                can_cleanup = await claim_cleanup_slot(
                    job_name="cron_slot_claim_cleanup",
                    slot_date=current_date,
                    worker_id=lock_service.worker_id,
                )
                if can_cleanup:
                    await self._cleanup_old_cron_slot_claims()
                    self._last_cron_slot_claim_cleanup_date = current_date
                else:
                    logger.debug("Cron slot claim cleanup already handled by another worker")

    async def _check_execution_history_toast_reclaim(self) -> None:
        """Rewrite a bloated execution_history TOAST file, at most once per ISO week.

        The week is settled as soon as this pass tries it: a lost claim, a busy
        table, a failed rewrite or a crash all wait for next week instead of
        retrying VACUUM FULL every 30 seconds.
        """
        tz = get_configured_timezone()
        now = datetime.now(tz)
        if not (now.hour == 4 and now.minute < 30):
            return

        current_week = iso_week_slot(now)
        if self._last_execution_history_toast_reclaim_week == current_week:
            return
        self._last_execution_history_toast_reclaim_week = current_week

        try:
            can_reclaim = await claim_cleanup_slot(
                job_name=EXECUTION_HISTORY_TOAST_RECLAIM_JOB,
                slot_date=current_week,
                worker_id=lock_service.worker_id,
            )
            if not can_reclaim:
                logger.debug("execution_history TOAST reclaim already handled for %s", current_week)
                return
            await reclaim_execution_history_toast()
        except Exception as e:
            logger.exception("Error reclaiming execution_history TOAST space: %s", e)

    async def _maintain_run_queue(self) -> None:
        """Retire stale queued runs, run the concurrency pass, and rehome or release queued runs.

        Runs on the leader. The run queue now carries concurrency-queued runs on a
        single instance too, so only the hand-back to a returning main stays
        cluster-only. Expiring first stops a long outage from replaying its whole
        backlog at once.
        """
        try:
            await workflow_concurrency.maintain()
        except Exception:
            logger.exception("Concurrency maintenance failed")
        try:
            expired = await run_queue.expire_late_rows()
            if expired:
                logger.info("Retired %d run queue rows past the misfire grace window", expired)
            for execution_id in await run_queue.expire_stranded_claims():
                logger.warning(
                    "Retired run %s: the instance that claimed it stopped before finishing",
                    execution_id,
                )
                await run_queue.notify_done(execution_id)
            if not settings.cluster_enabled:
                return
            retargeted = await run_queue.retarget_unclaimable_rows()
            if retargeted:
                logger.info("Moved %d queued runs off instances that cannot take work", retargeted)
            instances = await registry.list_instances()
            main = registry.find_main(instances)
            if main is not None and registry.is_live(main, now=datetime.now(timezone.utc)):
                released = await run_queue.release_waiting_for_main(main.id)
                if released:
                    logger.info("Released %d runs waiting for the main instance", released)
        except Exception:
            logger.exception("Run queue maintenance failed")

    async def _apply_automatic_weighting(self) -> None:
        """Give a newly joined instance a share so it does not sit idle."""
        if not settings.cluster_enabled:
            return
        try:
            await apply_automatic_weighting()
        except Exception:
            logger.exception("Automatic weighting failed")

    async def _cleanup_old_cron_slot_claims(self) -> None:
        async with async_session_maker() as db:
            deleted_count = await cleanup_cron_slot_claims(db)
            deleted_cleanup_claims = await cleanup_old_cleanup_slot_claims(db)
            if deleted_count > 0 or deleted_cleanup_claims > 0:
                await db.commit()
                logger.info(
                    "Cron slot claim cleanup completed: %d old slot claims, "
                    "%d old cleanup claims deleted",
                    deleted_count,
                    deleted_cleanup_claims,
                )

    async def _cleanup_expired_response_cache(self) -> None:
        from app.services.cache_rate_limit import response_cache

        async with async_session_maker() as db:
            deleted_count = await response_cache.cleanup_expired(db)
            if deleted_count > 0:
                await db.commit()
                logger.info(
                    "Response cache cleanup completed: %d expired entries deleted",
                    deleted_count,
                )


cron_scheduler = CronScheduler()
