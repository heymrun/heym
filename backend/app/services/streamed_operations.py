"""AI requests that can outlast a proxy's timeout and be retried without running twice.

A route keeps its JSON answer for every client that does not ask for an event stream. A
client that sends `Accept: text/event-stream` gets `result_stream`'s heartbeats until the
work ends, then one `result` or `error` event. The work runs detached in its own database
session and commits before the answer is sent, so a dropped connection neither stops it
nor loses what it saved.

With an `Idempotency-Key` header the request is recorded in `streamed_operations`. A copy
sent again with that key, after a dropped connection, waits for the first run and gets its
answer, even from another worker process, so the change it makes happens once.
"""

import asyncio
import hashlib
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import timedelta
from typing import Any, TypeVar

from fastapi import HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import StreamedOperation, User
from app.db.session import async_session_maker
from app.services import result_stream

logger = logging.getLogger(__name__)

T = TypeVar("T")
AiOperation = Callable[[AsyncSession, User], Awaitable[T]]

IDEMPOTENCY_HEADER = "Idempotency-Key"
AI_FAILED = "The AI request could not complete. Try again."
KEY_REUSED = "This Idempotency-Key was already used for a different request."
STOPPED = "The earlier request stopped before it finished. Try again."
GONE = "The earlier request is no longer available. Try again."
POLL_SECONDS = 1.0
# A run touches its row every heartbeat; four missed heartbeats mean its process is gone.
STALE_AFTER = timedelta(seconds=60)
RETENTION = timedelta(hours=1)
_KEY = re.compile(r"[A-Za-z0-9_.:-]{8,128}")


async def run_ai_operation(
    request: Request, db: AsyncSession, user: User, operation: AiOperation[T]
) -> T | StreamingResponse:
    """Run a route's AI work: as JSON from the request's session, or behind a stream.

    `operation` receives the session and user to use; it does the route's checks itself,
    so both answers apply the same authorization and raise the same HTTPExceptions.
    """
    if not result_stream.wants_event_stream(request):
        return await operation(db, user)
    key = idempotency_key(request)
    fingerprint = request_fingerprint(
        request.method, request.url.path, request.url.query, await request.body()
    )
    user_id = user.id
    # The work gets its own session; free the request's connection for the whole run.
    await db.commit()

    async def detached() -> T:
        async with async_session_maker() as session:
            session_user = await session.get(User, user_id)
            if session_user is None:
                raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="User not found")
            result = await operation(session, session_user)
            await session.commit()
            return result

    if key is None:
        return result_stream.stream_result(detached(), AI_FAILED)
    return await stream_once(user_id, key, fingerprint, detached)


def idempotency_key(request: Request) -> str | None:
    """The request's `Idempotency-Key`, or None; a malformed key is refused."""
    key = request.headers.get(IDEMPOTENCY_HEADER)
    if key is None:
        return None
    if not _KEY.fullmatch(key):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"{IDEMPOTENCY_HEADER} must be 8 to 128 letters, digits or _.:-",
        )
    return key


def request_fingerprint(method: str, path: str, query: str, body: bytes) -> str:
    """SHA-256 of what the request asks for, so a key cannot be reused for something else."""
    digest = hashlib.sha256()
    for part in (method.encode(), path.encode(), query.encode(), body):
        digest.update(len(part).to_bytes(8, "big"))
        digest.update(part)
    return digest.hexdigest()


async def stream_once(
    user_id: uuid.UUID,
    key: str,
    fingerprint: str,
    run: Callable[[], Awaitable[Any]],
) -> StreamingResponse:
    """Run `run` once per user and key; a repeat follows the first run's answer."""
    operation_id = await _claim(user_id, key, fingerprint)
    if operation_id is None:
        existing = await _existing(user_id, key)
        if existing is None:
            # Removed between the claim and the read: an hour-old key, start again.
            operation_id = await _claim(user_id, key, fingerprint)
        elif existing.fingerprint != fingerprint:
            raise HTTPException(status.HTTP_409_CONFLICT, detail=KEY_REUSED)
        else:
            return result_stream.event_stream(_follow(existing.id))
    if operation_id is None:
        return result_stream.event_stream(_follow(None))
    task = result_stream.detach(_run_recorded(operation_id, run))
    return result_stream.event_stream(result_stream.result_events(task))


async def _claim(user_id: uuid.UUID, key: str, fingerprint: str) -> uuid.UUID | None:
    async with async_session_maker() as session:
        await session.execute(
            delete(StreamedOperation).where(StreamedOperation.heartbeat_at < func.now() - RETENTION)
        )
        claimed = await session.execute(
            insert(StreamedOperation)
            .values(
                id=uuid.uuid4(),
                user_id=user_id,
                idempotency_key=key,
                fingerprint=fingerprint,
                status="running",
            )
            .on_conflict_do_nothing(constraint="uq_streamed_operations_user_key")
            .returning(StreamedOperation.id)
        )
        operation_id = claimed.scalar_one_or_none()
        await session.commit()
        return operation_id


async def _existing(user_id: uuid.UUID, key: str) -> StreamedOperation | None:
    async with async_session_maker() as session:
        found = await session.execute(
            select(StreamedOperation).where(
                StreamedOperation.user_id == user_id,
                StreamedOperation.idempotency_key == key,
            )
        )
        return found.scalar_one_or_none()


async def _run_recorded(
    operation_id: uuid.UUID, run: Callable[[], Awaitable[Any]]
) -> dict[str, Any]:
    """The run's final event, stored for copies of the request that come later."""
    work = asyncio.ensure_future(result_stream.settle(run(), AI_FAILED))
    while True:
        done, _ = await asyncio.wait({work}, timeout=result_stream.HEARTBEAT_SECONDS)
        if done:
            break
        await _record(operation_id)
    event = work.result()
    await _record(operation_id, event)
    return event


async def _record(operation_id: uuid.UUID, event: dict[str, Any] | None = None) -> None:
    """Move the heartbeat on; with `event`, also store it as the answer."""
    values: dict[str, Any] = {"heartbeat_at": func.now()}
    if event is not None:
        values.update(status="done", result=event)
    try:
        async with async_session_maker() as session:
            await session.execute(
                update(StreamedOperation)
                .where(StreamedOperation.id == operation_id)
                .values(**values)
            )
            await session.commit()
    except Exception:
        # The first client still gets its answer; only a retry would wait in vain.
        logger.warning("Could not record streamed operation %s", operation_id, exc_info=True)


async def _follow(operation_id: uuid.UUID | None) -> AsyncIterator[str]:
    """Heartbeats until the first run's answer is stored, then that answer."""
    yield result_stream.HEARTBEAT
    beat = time.monotonic()
    while True:
        row = await _state(operation_id) if operation_id is not None else None
        if row is None:
            event: dict[str, Any] = {"type": "error", "status": 410, "detail": GONE}
        elif row.status == "done" and row.result is not None:
            event = row.result
        elif row.stale:
            event = {"type": "error", "status": 503, "detail": STOPPED}
        else:
            if time.monotonic() - beat >= result_stream.HEARTBEAT_SECONDS:
                yield result_stream.HEARTBEAT
                beat = time.monotonic()
            await asyncio.sleep(POLL_SECONDS)
            continue
        yield result_stream.event_frame(event)
        return


async def _state(operation_id: uuid.UUID) -> Any:
    async with async_session_maker() as session:
        found = await session.execute(
            select(
                StreamedOperation.status,
                StreamedOperation.result,
                (StreamedOperation.heartbeat_at < func.now() - STALE_AFTER).label("stale"),
            ).where(StreamedOperation.id == operation_id)
        )
        return found.one_or_none()
