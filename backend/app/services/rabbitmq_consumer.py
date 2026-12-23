import asyncio
import hashlib
import hmac
import json
import logging
import secrets
import uuid
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from decimal import Decimal
from typing import Any, cast

import aio_pika
from aio_pika.abc import AbstractIncomingMessage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.analytics import upsert_workflow_analytics_snapshot
from app.api.workflows import (
    _persist_global_variables_from_execution,
    collect_referenced_workflows,
    get_credentials_context,
)
from app.db.models import Credential, ExecutionHistory, Workflow
from app.db.session import async_session_maker
from app.services.cluster.dispatch import dispatch_workflow, log_offloaded_run
from app.services.cluster.run_history import record_failed_dispatch
from app.services.credential_access import load_accessible_credential_ids
from app.services.credential_config import config_int
from app.services.distributed_lock import lock_service
from app.services.encryption import decrypt_config
from app.services.global_variables_service import get_global_variables_context
from app.services.hitl_service import build_default_public_base_url
from app.services.pending_execution import (
    needs_local_pending_persist,
    persist_pending_execution,
)
from app.services.workflow_executor import _to_json_compatible

logger = logging.getLogger("rabbitmq_consumer")


def _json_safe(value: Any) -> Any:
    """AMQP header values as JSON: the run's inputs are stored in execution history.

    The AMQP decoder turns timestamps into datetime (RabbitMQ's own ``x-death`` header
    carries one per dead-lettering), and byte arrays and decimals into bytes and Decimal,
    none of which JSON can hold.
    """
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    if isinstance(value, Decimal):
        return str(value)
    return value


# Keys only this process's consumer map, which never leaves the process; a new leader
# starts its consumers from scratch, so revisions never need to match across processes.
_REVISION_KEY = secrets.token_bytes(32)


def config_revision(config: dict[str, Any] | None) -> str:
    """A short keyed digest of a credential's decrypted config, or "unavailable" without one.

    It goes into the consumer key, so a consumer reconnects when the value changes and
    only then. `updated_at` would also change on a rewrite that keeps the value (a key
    rotation re-encrypting every row), and the ciphertext changes on every write because
    Fernet uses a fresh IV. An HMAC rather than a plain hash: if a consumer key ever
    reaches a log, a plain digest of a weak password could be checked against guesses.
    """
    if config is None:
        return "unavailable"
    encoded = json.dumps(config, sort_keys=True, default=str).encode("utf-8")
    return hmac.new(_REVISION_KEY, encoded, hashlib.sha256).hexdigest()[:16]


def _canonical_id(credential_id: Any) -> str | None:
    """A credential id in the spelling ids are compared in, or None when it is not a UUID."""
    try:
        return str(uuid.UUID(str(credential_id)))
    except ValueError:
        return None


class ConsumerInfo:
    def __init__(
        self,
        workflow_id: uuid.UUID,
        credential_id: str,
        queue_name: str,
        node_id: str,
    ) -> None:
        self.workflow_id = workflow_id
        self.credential_id = credential_id
        self.queue_name = queue_name
        self.node_id = node_id
        self.consumer_tag: str | None = None
        self.connection: aio_pika.abc.AbstractConnection | None = None
        self.channel: aio_pika.abc.AbstractChannel | None = None
        self.queue: aio_pika.abc.AbstractQueue | None = None
        # The event loop only holds tasks weakly. Without this reference a start task
        # waiting on the broker could be garbage-collected mid-connect, and the consumer
        # would stay registered without ever consuming.
        self.start_task: asyncio.Task[None] | None = None


class RabbitMQConsumerManager:
    def __init__(self) -> None:
        self._running = False
        self._task: asyncio.Task | None = None
        self._consumers: dict[str, ConsumerInfo] = {}
        self._lock = asyncio.Lock()
        self._was_leader = False

    def _get_consumer_key(
        self,
        workflow_id: uuid.UUID,
        node_id: str,
        credential_id: str,
        queue_name: str,
        revision: str,
    ) -> str:
        """Identify a consumer by everything it connected with.

        `_sync_consumers` stops consumers whose key disappears and starts new ones, so
        a changed credential value, a different credential or a renamed queue reconnects
        on the next sync. `connect_robust` would otherwise keep reconnecting with the
        settings it started with.
        """
        return f"{workflow_id}_{node_id}_{credential_id}_{queue_name}_{revision}"

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info("RabbitMQ consumer manager started (worker_id=%s)", lock_service.worker_id)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        await self._stop_all_consumers()
        logger.info("RabbitMQ consumer manager stopped")

    async def _stop_all_consumers(self) -> None:
        async with self._lock:
            for key, consumer in list(self._consumers.items()):
                await self._stop_consumer(consumer)
            self._consumers.clear()

    async def _run_loop(self) -> None:
        await asyncio.sleep(5)

        while self._running:
            try:
                is_leader = lock_service.is_leader

                if is_leader and not self._was_leader:
                    logger.info("Becoming leader, starting consumers...")
                    self._was_leader = True

                if not is_leader and self._was_leader:
                    logger.info("Lost leadership, stopping consumers...")
                    await self._stop_all_consumers()
                    self._was_leader = False

                if is_leader:
                    await self._sync_consumers()

            except Exception as e:
                logger.exception("Error in RabbitMQ consumer sync loop: %s", e)
            await asyncio.sleep(30)

    async def _sync_consumers(self) -> None:
        wanted: dict[str, tuple[ConsumerInfo, dict[str, Any] | None]] = {}
        async with async_session_maker() as db:
            workflows = await self._get_workflows_with_rabbitmq_receive(db)
            receive_nodes = [
                (workflow, node)
                for workflow in workflows
                for node in self._find_rabbitmq_receive_nodes(workflow.nodes)
            ]
            # A credential id alone grants nothing: the workflow's owner must be able to use it.
            allowed = {
                owner_id: await load_accessible_credential_ids(db, owner_id)
                for owner_id in {workflow.owner_id for workflow, _ in receive_nodes}
            }
            # Compared in one spelling: a node that names a credential in upper case or in
            # braces names the same credential. A refused id is not loaded at all.
            usable: list[str | None] = []
            for workflow, node in receive_nodes:
                credential_id = _canonical_id(node.get("data", {}).get("credentialId"))
                usable.append(
                    credential_id if credential_id in allowed[workflow.owner_id] else None
                )
            configs = await self._load_credential_configs(db, {c for c in usable if c})

        for (workflow, node), usable_id in zip(receive_nodes, usable):
            node_id = node.get("id", "")
            node_data = node.get("data", {})
            credential_id = node_data.get("credentialId")
            queue_name = node_data.get("rabbitmqQueueName", "")

            if not credential_id or not queue_name:
                continue

            # A node whose credential is refused keeps no config, so _start_consumer reports it.
            config = configs.get(usable_id)
            key = self._get_consumer_key(
                workflow.id, node_id, credential_id, queue_name, config_revision(config)
            )
            consumer_info = ConsumerInfo(
                workflow_id=workflow.id,
                credential_id=credential_id,
                queue_name=queue_name,
                node_id=node_id,
            )
            wanted[key] = (consumer_info, config)

        async with self._lock:
            # Stop first: a reconnect replaces a consumer on the same queue, and the old
            # one should not still be taking messages while the new one starts.
            for key in set(self._consumers) - set(wanted):
                consumer = self._consumers.pop(key, None)
                if consumer is None:
                    continue  # its start failed meanwhile and unregistered it
                await self._stop_consumer(consumer)
                logger.info(
                    "Unregistered RabbitMQ consumer for workflow %s, queue %s",
                    consumer.workflow_id,
                    consumer.queue_name,
                )

            for key, (consumer_info, config) in wanted.items():
                if key in self._consumers:
                    continue
                self._consumers[key] = consumer_info
                consumer_info.start_task = asyncio.create_task(
                    self._start_consumer(consumer_info, config)
                )
                logger.info(
                    "Registered RabbitMQ consumer for workflow %s, queue %s",
                    consumer_info.workflow_id,
                    consumer_info.queue_name,
                )

    async def _load_credential_configs(
        self, db: AsyncSession, credential_ids: set[str]
    ) -> dict[str, dict[str, Any]]:
        """Decrypted configs by credential id; missing or unreadable ones are left out."""
        parsed: dict[uuid.UUID, str] = {}
        for credential_id in credential_ids:
            try:
                parsed[uuid.UUID(credential_id)] = credential_id
            except ValueError:
                continue
        if not parsed:
            return {}

        result = await db.execute(
            select(Credential.id, Credential.encrypted_config).where(
                Credential.id.in_(list(parsed))
            )
        )
        configs: dict[str, dict[str, Any]] = {}
        for credential_uuid, encrypted_config in result.all():
            try:
                configs[parsed[credential_uuid]] = decrypt_config(encrypted_config)
            except Exception:
                # Reported once, by _start_consumer, rather than on every sync.
                continue
        return configs

    async def _get_workflows_with_rabbitmq_receive(self, db: AsyncSession) -> list[Workflow]:
        result = await db.execute(select(Workflow))
        all_workflows = result.scalars().all()
        return [w for w in all_workflows if self._has_rabbitmq_receive_node(w.nodes)]

    def _has_rabbitmq_receive_node(self, nodes: list[dict]) -> bool:
        return any(
            n.get("type") == "rabbitmq"
            and n.get("data", {}).get("rabbitmqOperation") == "receive"
            and n.get("data", {}).get("active", True) is not False
            for n in nodes
        )

    def _find_rabbitmq_receive_nodes(self, nodes: list[dict]) -> list[dict]:
        return [
            n
            for n in nodes
            if n.get("type") == "rabbitmq"
            and n.get("data", {}).get("rabbitmqOperation") == "receive"
            and n.get("data", {}).get("active", True) is not False
        ]

    async def _start_consumer(
        self,
        consumer_info: ConsumerInfo,
        config: dict[str, Any] | None,
    ) -> None:
        """Connect with the config the consumer's key was computed from.

        Reading the credential again here could pick up a newer value than the key
        records, and the consumer would then never be replaced for that edit.
        """
        try:
            if config is None:
                logger.error(
                    "Credential %s not found or unreadable for workflow %s",
                    consumer_info.credential_id,
                    consumer_info.workflow_id,
                )
                return

            host = config.get("rabbitmq_host", "localhost")
            # The credential form's Port is optional ("default: 5672") and saves "" when cleared.
            port = config_int(config, "rabbitmq_port", 5672)
            username = config.get("rabbitmq_username", "guest")
            password = config.get("rabbitmq_password", "guest")
            vhost = config.get("rabbitmq_vhost", "/")

            connection = await aio_pika.connect_robust(
                host=host,
                port=port,
                login=username,
                password=password,
                virtualhost=vhost,
            )
            consumer_info.connection = connection

            channel = await connection.channel()
            consumer_info.channel = channel

            await channel.set_qos(prefetch_count=1)

            # A passive declare registers the queue with the robust channel, which then
            # restores it and its consumer after a reconnect. get_queue(ensure=False)
            # skips that registration: after a broker restart the connection came back
            # with no consumer, and the key stayed registered, so nothing replaced it.
            queue = await channel.declare_queue(consumer_info.queue_name, passive=True)
            consumer_info.queue = queue

            async def on_message(message: AbstractIncomingMessage) -> None:
                await self._handle_message(
                    consumer_info.workflow_id,
                    consumer_info.node_id,
                    message,
                )

            consumer_info.consumer_tag = await queue.consume(on_message)
            logger.info(
                "Started consuming from queue %s for workflow %s",
                consumer_info.queue_name,
                consumer_info.workflow_id,
            )

        except Exception as e:
            logger.exception(
                "Failed to start consumer for workflow %s: %s",
                consumer_info.workflow_id,
                e,
            )
            await self._forget_failed_start(consumer_info)

    async def _forget_failed_start(self, consumer_info: ConsumerInfo) -> None:
        """Close what a failed start opened and unregister it, so the next sync retries.

        A broker that is not accepting connections yet, or a queue its producer has not
        declared yet, used to leave the consumer registered without a connection: every
        later sync skipped its key and the trigger stayed dead until Heym restarted.
        """
        connection = consumer_info.connection
        if connection is not None and not connection.is_closed:
            try:
                await connection.close()
            except Exception as e:
                logger.error(
                    "Error closing failed consumer for workflow %s: %s",
                    consumer_info.workflow_id,
                    e,
                )
        for key, registered in list(self._consumers.items()):
            if registered is consumer_info:
                del self._consumers[key]

    async def _stop_consumer(self, consumer_info: ConsumerInfo) -> None:
        """Cancel the consumer, then close its channel and connection.

        Each step runs even if an earlier one fails. This used to call `channel.cancel()`,
        which aio-pika channels don't have: the AttributeError skipped both closes, and
        the old connection kept consuming next to its replacement.
        """
        start_task = consumer_info.start_task
        if start_task is not None and not start_task.done():
            # Still connecting: stop it, or it would finish after this and leave a
            # connection nobody closes.
            start_task.cancel()
            await asyncio.gather(start_task, return_exceptions=True)

        steps: list[tuple[str, Callable[[], Awaitable[object]]]] = []
        queue, channel, connection = (
            consumer_info.queue,
            consumer_info.channel,
            consumer_info.connection,
        )
        if queue is not None and consumer_info.consumer_tag and channel and not channel.is_closed:
            tag = consumer_info.consumer_tag
            steps.append(("cancel", lambda: queue.cancel(tag)))
        if channel is not None and not channel.is_closed:
            steps.append(("close channel", channel.close))
        if connection is not None and not connection.is_closed:
            steps.append(("close connection", connection.close))

        for step, action in steps:
            try:
                await action()
            except Exception as e:
                logger.error(
                    "Error stopping consumer for workflow %s (%s): %s",
                    consumer_info.workflow_id,
                    step,
                    e,
                )

    async def _handle_message(
        self,
        workflow_id: uuid.UUID,
        node_id: str,
        message: AbstractIncomingMessage,
    ) -> None:
        logger.info(
            "Received message for workflow %s from queue, message_id: %s",
            workflow_id,
            message.message_id,
        )

        execution_id: uuid.UUID | None = None
        inputs: dict[str, Any] | None = None

        try:
            async with async_session_maker() as db:
                workflow_result = await db.execute(
                    select(Workflow).where(Workflow.id == workflow_id)
                )
                workflow = workflow_result.scalar_one_or_none()

                if not workflow:
                    logger.error("Workflow %s not found", workflow_id)
                    await message.nack(requeue=True)
                    return

                trigger_node = next(
                    (n for n in workflow.nodes if n.get("id") == node_id),
                    None,
                )
                if not trigger_node:
                    logger.warning(
                        "Trigger node %s not found in workflow %s, rejecting message",
                        node_id,
                        workflow_id,
                    )
                    await message.nack(requeue=False)
                    return

                node_data = trigger_node.get("data", {})
                if node_data.get("active") is False:
                    logger.info(
                        "Trigger node %s in workflow %s is deactivated, rejecting message",
                        node_id,
                        workflow_id,
                    )
                    await message.nack(requeue=True)
                    return

            body_str = message.body.decode()
            try:
                body = json.loads(body_str)
            except json.JSONDecodeError:
                body = body_str

            message_data: dict[str, Any] = {
                "body": body,
                "headers": _json_safe(dict(message.headers)) if message.headers else {},
                "message_id": message.message_id,
                "routing_key": message.routing_key,
                "exchange": message.exchange,
                "timestamp": message.timestamp.isoformat() if message.timestamp else None,
            }

            async with async_session_maker() as db:
                workflow_result = await db.execute(
                    select(Workflow).where(Workflow.id == workflow_id)
                )
                workflow = workflow_result.scalar_one_or_none()

                if not workflow:
                    logger.error("Workflow %s not found", workflow_id)
                    await message.nack(requeue=True)
                    return

                workflow_cache = await collect_referenced_workflows(
                    db, workflow.nodes, actor_user_id=workflow.owner_id
                )
                credentials_context = await get_credentials_context(db, workflow.owner_id)
                global_variables_context = await get_global_variables_context(db, workflow.owner_id)

                inputs = cast(
                    dict[str, Any],
                    _to_json_compatible(
                        {
                            "triggered_by": "rabbitmq",
                            "trigger_node_id": node_id,
                            **message_data,
                        }
                    ),
                )

                from app.services.execution_cancellation import (
                    clear_execution,
                    register_execution,
                )

                execution_id = uuid.uuid4()
                cancel_event = register_execution(
                    workflow_id=workflow.id,
                    execution_id=execution_id,
                    inputs=inputs,
                    trigger_source="rabbitmq",
                    actor_user_id=workflow.owner_id,
                )
                try:
                    result = await dispatch_workflow(
                        workflow_id=workflow.id,
                        nodes=workflow.nodes,
                        edges=workflow.edges,
                        inputs=inputs,
                        workflow_cache=workflow_cache,
                        trigger_source="rabbitmq",
                        credentials_owner_id=workflow.owner_id,
                        execution_id=execution_id,
                        credentials_context=credentials_context,
                        global_variables_context=global_variables_context,
                        trace_user_id=workflow.owner_id,
                        actor_user_id=workflow.owner_id,
                        cancel_event=cancel_event,
                        timeout_seconds=getattr(workflow, "workflow_timeout_seconds", None),
                        concurrency_limit=workflow.concurrency_limit,
                        run_in_thread=True,
                    )
                finally:
                    clear_execution(
                        execution_id, handle=getattr(cancel_event, "_execution_handle", None)
                    )

                # An offloaded run's history is written where it ran, or by the
                # dispatcher itself when the queue retired it before it ran.
                if getattr(result, "history_written", False):
                    log_offloaded_run(
                        logger, workflow_id=workflow.id, trigger="RabbitMQ trigger", result=result
                    )
                    if getattr(result, "status", None) in {"success", "pending"}:
                        await message.ack()
                    else:
                        await message.nack(requeue=False)
                    return

                if needs_local_pending_persist(result):
                    history_entry, _ = await persist_pending_execution(
                        db=db,
                        workflow=workflow,
                        enriched_inputs=inputs,
                        execution_result=result,
                        trigger_source="rabbitmq",
                        credentials_owner_id=workflow.owner_id,
                        trace_user_id=workflow.owner_id,
                        public_base_url=build_default_public_base_url(),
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
                    await message.ack()
                    logger.info("Workflow %s paused for human review via RabbitMQ", workflow.id)
                    return

                history_entry = ExecutionHistory(
                    id=execution_id,
                    workflow_id=workflow.id,
                    inputs=inputs,
                    outputs=result.outputs,
                    node_results=result.node_results,
                    status=result.status,
                    execution_time_ms=result.execution_time_ms,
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
                        inputs=sub_exec.inputs,
                        outputs=sub_exec.outputs,
                        node_results=sub_exec.node_results,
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
                    result.node_results,
                    result.sub_workflow_executions,
                )

                await db.commit()

                if result.status == "success":
                    await message.ack()
                    logger.info(
                        "Workflow %s executed successfully via RabbitMQ trigger",
                        workflow_id,
                    )
                else:
                    await message.nack(requeue=False)
                    logger.warning(
                        "Workflow %s failed via RabbitMQ trigger",
                        workflow_id,
                    )

        except Exception as e:
            logger.exception(
                "Failed to execute workflow %s via RabbitMQ trigger: %s",
                workflow_id,
                e,
            )
            if execution_id is not None:
                try:
                    await record_failed_dispatch(
                        execution_id=execution_id,
                        workflow_id=workflow_id,
                        inputs=inputs or {},
                        trigger_source="rabbitmq",
                        message=str(e)
                        or f"Failed to execute workflow {workflow_id} via RabbitMQ trigger",
                    )
                except Exception as record_exc:
                    logger.exception(
                        "Failed to record failed dispatch for execution %s (workflow %s): %s",
                        execution_id,
                        workflow_id,
                        record_exc,
                    )
            await message.nack(requeue=False)


rabbitmq_consumer_manager = RabbitMQConsumerManager()
