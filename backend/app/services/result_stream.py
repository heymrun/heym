"""Keep long-running JSON operations alive across HTTP proxies."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable
from typing import Any

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse

logger = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 15.0
HEARTBEAT = ": heartbeat\n\n"
RUN_FAILED = "The run could not complete."
# no-transform keeps Cloudflare from compressing (and so buffering) the stream; nginx reads
# X-Accel-Buffering.
STREAM_HEADERS = {"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"}
_RUNNING: set[asyncio.Task[Any]] = set()


def wants_event_stream(request: Request) -> bool:
    """Whether the client asked for the heartbeat stream instead of a JSON body."""
    return "text/event-stream" in request.headers.get("accept", "")


async def settle(operation: Awaitable[Any], failure_detail: str = RUN_FAILED) -> dict[str, Any]:
    """The operation's final event: its result, or the error a client can show."""
    try:
        return {"type": "result", "result": jsonable_encoder(await operation)}
    except HTTPException as exc:
        return {"type": "error", "status": exc.status_code, "detail": exc.detail}
    except Exception:
        logger.exception("Streamed operation failed")
        return {"type": "error", "status": 500, "detail": failure_detail}


def event_frame(event: dict[str, Any]) -> str:
    """One `data:` event of the stream."""
    return f"data: {json.dumps(event)}\n\n"


def detach(work: Awaitable[Any]) -> asyncio.Task[Any]:
    """Run work that outlives the request that started it, such as after a disconnect."""
    task = asyncio.ensure_future(work)
    _RUNNING.add(task)
    task.add_done_callback(_RUNNING.discard)
    return task


async def result_events(task: asyncio.Task[dict[str, Any]]) -> AsyncIterator[str]:
    """Send immediately, then heartbeat until the independently owned run finishes."""
    yield HEARTBEAT
    while not task.done():
        done, _ = await asyncio.wait({task}, timeout=HEARTBEAT_SECONDS)
        if not done:
            yield HEARTBEAT
    yield event_frame(task.result())


def event_stream(events: AsyncIterator[str]) -> StreamingResponse:
    """An event-stream response that no proxy in between should buffer."""
    return StreamingResponse(events, media_type="text/event-stream", headers=STREAM_HEADERS)


def stream_result(operation: Awaitable[Any], failure_detail: str = RUN_FAILED) -> StreamingResponse:
    """Stream a result without cancelling its work when the listener disconnects."""
    return event_stream(result_events(detach(settle(operation, failure_detail))))
